from __future__ import annotations

import json
import re
from pathlib import Path

from PIL import Image, ImageOps


def parse_pages(spec: str | None, count: int) -> list[int]:
    if spec is None or spec == "all":
        return list(range(1, count + 1))
    pages = set()
    for piece in spec.split(","):
        if not re.fullmatch(r"\d+(?:-\d+)?", piece.strip()):
            raise ValueError(f"Invalid page selection: {piece!r}. Use 2-5,8 or all.")
        lo, _, hi = piece.strip().partition("-")
        start, stop = int(lo), int(hi or lo)
        if not 1 <= start <= stop <= count:
            raise ValueError(f"Page range {piece} is outside 1-{count}.")
        pages.update(range(start, stop + 1))
    return sorted(pages)


def safe_slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "-", text).strip("-")[:100] or "score"


class Source:
    def __init__(self, path: Path, dpi: int):
        self.path = path
        self.dpi = dpi
        self.doc = None
        self.image = None
        if path.suffix.lower() == ".pdf":
            import pypdfium2 as pdfium
            self.doc = pdfium.PdfDocument(path)
            self.count = len(self.doc)
        else:
            with Image.open(path) as im:
                self.image = ImageOps.exif_transpose(im).convert("RGB")
            self.count = 1

    def render(self, page: int) -> Image.Image:
        if not 1 <= page <= self.count:
            raise ValueError(f"Page {page} is outside 1-{self.count}")
        if self.doc is None:
            return self.image.copy()
        pg = self.doc[page - 1]
        bitmap = pg.render(scale=self.dpi / 72)
        try:
            return bitmap.to_pil().convert("RGB").copy()
        finally:
            bitmap.close()
            pg.close()

    def close(self):
        if self.doc is not None:
            self.doc.close()


def jobs_for(source: Source, pages: list[int], manifest: Path | None) -> list[dict]:
    if manifest is None:
        return [{"id": f"page-{p:03}", "title": f"{source.path.stem} - page {p}", "page": p} for p in pages]
    raw = json.loads(manifest.read_text())
    items = raw.get("exercises", []) if isinstance(raw, dict) else raw
    if not isinstance(items, list) or not items:
        raise ValueError("Manifest must contain a nonempty exercises list.")
    result, seen = [], set()
    for item in items:
        page = item["page"]
        if not isinstance(page, int) or not 1 <= page <= source.count:
            raise ValueError(f"Invalid manifest page: {page}")
        if page not in pages:
            continue
        slug = safe_slug(item.get("id", item.get("slug", item["title"])))
        if slug in seen:
            raise ValueError(f"Duplicate output id: {slug}")
        seen.add(slug)
        entry = {"id": slug, "title": item["title"], "page": page}
        if "crop" in item:
            box, size = item["crop"], item["source_size"]
            if len(box) != 4 or len(size) != 2 or not (0 <= box[0] < box[2] <= size[0] and
                                                     0 <= box[1] < box[3] <= size[1]):
                raise ValueError(f"Invalid crop for {slug}")
            entry.update(crop=box, source_size=size)
        result.append(entry)
    if not result:
        raise ValueError("No manifest exercises match the selected pages.")
    return result


def crop_job(image: Image.Image, job: dict) -> Image.Image:
    if "crop" not in job:
        return image.copy()
    w, h = job["source_size"]
    x0, y0, x1, y1 = job["crop"]
    box = (round(x0 * image.width / w), round(y0 * image.height / h),
           round(x1 * image.width / w), round(y1 * image.height / h))
    return image.crop(box)
