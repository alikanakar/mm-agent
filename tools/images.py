"""Image housekeeping, free and local.

working_copy(path, max_width): a copy no wider than max_width, written beside the original as <stem>.<width>.jpg.
  Any image wider than the composition can make Chrome return black frames in a parallel render, so scenes use the copy and
  the original stays for provenance. Returns the original path unchanged when it is already narrow enough.
trim(path): removes uniform borders (paper margins, panel frames) from a generated still. The agent runs it after looking at
  the image, never automatically.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops


class ImageError(Exception):
    pass


def working_copy(path: Path, max_width: int = 1920) -> dict:
    if not path.is_file():
        raise ImageError(f"no such image: {path}")
    with Image.open(path) as im:
        w, h = im.size
        if w <= max_width:
            return {"file": str(path), "width": w, "height": h, "copied": False}
        nh = round(h * max_width / w)
        out = path.with_name(f"{path.stem}.{max_width}.jpg")
        if not out.is_file():
            im.convert("RGB").resize((max_width, nh), Image.LANCZOS).save(out, quality=92, optimize=True)
    return {"file": str(out), "width": max_width, "height": nh, "copied": True, "original": str(path), "original_width": w}


def trim(path: Path, out: Path | None = None, tolerance: int = 18, pad: int = 0) -> dict:
    """Crop away a uniform border. The border colour is sampled from the corners; tolerance is the colour distance allowed."""
    if not path.is_file():
        raise ImageError(f"no such image: {path}")
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        corners = [rgb.getpixel((0, 0)), rgb.getpixel((w - 1, 0)), rgb.getpixel((0, h - 1)), rgb.getpixel((w - 1, h - 1))]
        bg = tuple(sum(c[i] for c in corners) // 4 for i in range(3))
        diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, bg)).convert("L").point(lambda v: 255 if v > tolerance else 0)
        box = diff.getbbox()
        if not box:
            raise ImageError("the image is one flat colour; nothing to trim")
        x0, y0, x1, y1 = box
        x0, y0, x1, y1 = max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad)
        if (x0, y0, x1, y1) == (0, 0, w, h):
            return {"file": str(path), "trimmed": False, "width": w, "height": h}
        dest = out or path.with_name(f"{path.stem}.trim{path.suffix}")
        rgb.crop((x0, y0, x1, y1)).save(dest, quality=95)
    return {"file": str(dest), "trimmed": True, "box": [x0, y0, x1, y1], "width": x1 - x0, "height": y1 - y0, "border_rgb": bg}


def remove_background(path: Path, out: Path | None = None, model: str = "u2net") -> dict:
    """Cut the subject out of a still with rembg (local, free): writes <stem>-fg.png with transparency beside the original,
    or at `out`. Returns the file, its size, and how much of the frame the subject covers (a sanity number: near 0 or
    near 100 means the cut failed)."""
    from rembg import new_session, remove

    if not path.is_file():
        raise ImageError(f"no such image: {path}")
    out = out or path.with_name(path.stem + "-fg.png")
    session = new_session(model)
    with Image.open(path) as im:
        im = im.convert("RGB")
        cut = remove(im, session=session)
        cut.save(out)
        alpha = cut.getchannel("A")
        hist = alpha.histogram()
        opaque = sum(hist[128:]) / (cut.size[0] * cut.size[1]) * 100
    return {"file": str(out), "width": cut.size[0], "height": cut.size[1], "subject_percent": round(opaque, 1), "model": model}
