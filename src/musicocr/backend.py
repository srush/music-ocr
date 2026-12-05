"""Copista adapter: explicit devices, model reuse, safe precision on pre-Ampere GPUs.

The detector tensor preparation/decoding follows KobiMusic copisteria (Apache-2.0).
See THIRD_PARTY.md and vendor/copisteria/NOTICE.
"""
from __future__ import annotations

import math

import numpy as np
import torch

from copisteria import read, write
from copisteria.detect import Detector, imgsz_for, measure_space, staff_space
from copisteria.paths import EVIDENCE
from copisteria.revise import read_revised
from copisteria.vision.page.staves import find_staves


class CompatibleDetector(Detector):
    def run_array(self, arr, s, conf=0.05, cand_conf=None):
        h, w = arr.shape
        height, width = math.ceil(h / 32) * 32, math.ceil(w / 32) * 32
        x = torch.ones(1, 1, height, width, device=self.device)
        x[0, 0, :h, :w] = torch.from_numpy(arr).to(self.device)
        # Upstream always uses CUDA bfloat16, unsupported on an RTX 2080 Ti.
        # Keep float32 there instead of quietly producing unreliable float16 values.
        bf16 = self.device.startswith("cuda") and torch.cuda.get_device_capability(self.device)[0] >= 8
        with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16, enabled=bf16):
            output = self.model(x)
        dets = self._records(self.M.decode(self.model, output, thresh=conf)[0], s)
        if cand_conf is None:
            return dets
        candidates = [r for r in self._records(self.M.decode(self.model, output, thresh=cand_conf)[0], s)
                      if r["conf"] < conf]
        boxes = [[v * s for v in r["xyxy"]] for r in dets + candidates]
        return dets, candidates, self.features(output["f"], boxes, height, width)


class Engine:
    def __init__(self, device: str, threads: int = 4):
        torch.set_num_threads(threads)
        self.device = device
        self.detector = CompatibleDetector(device=device)
        self.model = read.load_model(EVIDENCE, device)

    def transcribe(self, image):
        gray = image.convert("L")
        ink = find_staves(gray).spacing
        array, scale = self.detector.prepare(gray, 2048)
        detections = self.detector.run_array(array, scale)
        size = imgsz_for(staff_space(ink, measure_space(detections)), max(gray.size))
        if size != 2048:
            array, scale = self.detector.prepare(gray, size)
            detections = self.detector.run_array(array, scale)
        rd = read_revised(detections, *gray.size, self.model, device=self.device,
                          attention=False, image=gray)
        xml = write.write(rd, image=gray)
        return xml, rd, {"input_size": size, "detections": len(detections),
                         "staves": len(rd.layout.staves), "systems": len(rd.layout.systems),
                         "system_staves": [len(s.staves) for s in rd.layout.systems],
                         "staff_spacing": round(rd.layout.sp, 3)}


def uncertainties(rd, threshold=0.8) -> list[dict]:
    """Model probabilities are review hints, never calibrated accuracy estimates."""
    flags = []
    for symbol in rd.layout.syms:
        token = rd.tok.get(symbol.i)
        if not token or token["real"]["p"] < 0.5:
            continue
        cls = token["cls"]["v"]
        if not cls.startswith(("note", "rest", "measure")):
            continue
        fields = ("cls", "pos", "alter", "dots", "tup") if not cls.startswith("measure") else ("clef", "key", "time")
        uncertain = {k: token[k] for k in fields if k in token and token[k]["p"] < threshold}
        if uncertain:
            flags.append({"symbol": symbol.i, "class": cls, "staff": symbol.staff + 1,
                          "bar_on_staff": symbol.bar + 1, "box": list(symbol.box), "fields": uncertain})
    return flags
