"""Conservative geometry correction; do not erase staves or small notation."""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image, ImageOps


def deskew(image: Image.Image) -> tuple[Image.Image, dict]:
    gray = np.asarray(ImageOps.grayscale(image))
    scale = min(1.0, 1600 / max(gray.shape))
    small = cv2.resize(gray, None, fx=scale, fy=scale) if scale < 1 else gray
    _, ink = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    lines = cv2.HoughLinesP(ink, 1, np.pi / 1800, threshold=80,
                            minLineLength=max(100, small.shape[1] // 4), maxLineGap=20)
    candidates = []
    if lines is not None:
        for x1, y1, x2, y2 in lines.reshape(-1, 4):
            angle = float(np.degrees(np.arctan2(y2 - y1, x2 - x1)))
            if abs(angle) <= 5:
                candidates.append((angle, float(np.hypot(x2 - x1, y2 - y1))))
    angle = 0.0
    if len(candidates) >= 5:
        values = np.array([a for a, _ in candidates])
        middle = np.median(values)
        stable = [(a, w) for a, w in candidates if abs(a - middle) < 0.3]
        if len(stable) >= 5:
            angle = float(np.average([a for a, _ in stable], weights=[w for _, w in stable]))
    if abs(angle) < 0.12:
        angle = 0.0
    result = ImageOps.grayscale(image)
    if angle:
        # PIL's positive angle moves a right-descending line counterclockwise to horizontal.
        result = result.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    return result, {"rotation_degrees": round(angle, 4), "line_candidates": len(candidates)}


def prepare(image: Image.Image, mode: str = "deskew") -> tuple[Image.Image, dict]:
    image = ImageOps.exif_transpose(image).convert("RGB")
    if mode == "raw":
        return image.convert("L"), {"rotation_degrees": 0.0, "mode": mode}
    out, info = deskew(image)
    return out, {**info, "mode": mode}
