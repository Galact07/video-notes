"""Pull candidate screenshots out of the video and drop near-duplicates."""

from __future__ import annotations

import base64
import glob
import io
import os
import subprocess
from dataclasses import dataclass

from PIL import Image, ImageStat


@dataclass
class Frame:
    id: str
    t: float
    path: str


def sample_interval(duration: float) -> float:
    # ~400 samples whatever the length: every 5s for short videos, 20s max for long ones.
    return min(20.0, max(5.0, duration / 400))


def extract_frames(video_path: str, duration: float, outdir: str) -> list[Frame]:
    os.makedirs(outdir, exist_ok=True)
    step = sample_interval(duration)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y",
         "-skip_frame", "nokey",  # decode keyframes only: much faster on long videos
         "-i", video_path,
         "-vf", f"fps=1/{step},scale='min(1280,iw)':-2",
         "-vsync", "vfr", "-q:v", "3",
         os.path.join(outdir, "raw_%05d.jpg")],
        check=True,
    )
    paths = sorted(glob.glob(os.path.join(outdir, "raw_*.jpg")))
    return _dedupe([Frame(f"F{i:04d}", i * step, p) for i, p in enumerate(paths)])


def _signature(im: Image.Image) -> bytes:
    return im.convert("L").resize((128, 72)).tobytes()


def _changed(a: bytes, b: bytes) -> float:
    """Share of pixels that changed clearly. Slides that differ only in their
    text change well under 1% of pixels, so a mean difference is too blunt."""
    return sum(abs(x - y) > 40 for x, y in zip(a, b)) / len(a)


def _dedupe(frames: list[Frame], min_change: float = 0.0008) -> list[Frame]:
    """Keep a frame only if it differs visibly from the last kept one, and
    skip black/blank frames (fades, transitions)."""
    kept: list[Frame] = []
    last = None
    for fr in frames:
        with Image.open(fr.path) as im:
            stat = ImageStat.Stat(im.convert("L"))
            sig = _signature(im)
        if stat.mean[0] < 12 or stat.stddev[0] < 4:
            continue
        if last is None or _changed(sig, last) > min_change:
            kept.append(fr)
            last = sig
    return kept


def pick_evenly(frames: list[Frame], limit: int) -> list[Frame]:
    if len(frames) <= limit:
        return frames
    step = len(frames) / limit
    return [frames[int(i * step)] for i in range(limit)]


def to_base64_jpeg(path: str, width: int = 768) -> str:
    with Image.open(path) as im:
        im = im.convert("RGB")
        if im.width > width:
            im = im.resize((width, round(im.height * width / im.width)))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=72)
    return base64.standard_b64encode(buf.getvalue()).decode()
