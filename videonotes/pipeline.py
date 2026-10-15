"""End to end: link or file in, PDF (and optional PowerPoint) out."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict

from . import frames as fr
from . import source, transcript
from .notes import make_notes
from .pdf import render_pdf
from .slides import render_pptx

# (stage, share of the progress bar) in pipeline order
STAGES = [("download", 0.15), ("transcript", 0.20), ("frames", 0.10), ("notes", 0.50), ("render", 0.05)]


class Progress:
    def __init__(self, callback=None):
        self.callback = callback or (lambda pct, msg: print(f"[{pct:5.1f}%] {msg}"))
        self.stage = STAGES[0][0]
        self.fraction = 0.0

    def start(self, stage: str, message: str):
        self.stage, self.fraction = stage, 0.0
        self(message)

    def __call__(self, message: str, progress: float | None = None):
        if progress is not None:  # messages without a number keep the bar where it is
            self.fraction = progress
        done = 0.0
        for name, share in STAGES:
            if name == self.stage:
                done += share * self.fraction
                break
            done += share
        self.callback(round(done * 100, 1), message)


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:60] or "video-notes"


def run(*, url: str | None = None, file: str | None = None, workdir: str,
        language: str = "English", pptx: bool = False, on_progress=None) -> dict:
    os.makedirs(workdir, exist_ok=True)
    p = Progress(on_progress)

    p.start("download", "Fetching video")
    vid = source.from_youtube(url, workdir, log=p) if url else source.from_file(file)

    p.start("transcript", "Reading transcript")
    lines = transcript.parse_vtt(vid.subtitle_path) if vid.subtitle_path else []
    if not lines:
        lines = transcript.transcribe_audio(vid.video_path, log=p)
    if not lines:
        raise RuntimeError("No speech found in this video, so there is nothing to take notes on")
    blocks = transcript.to_blocks(lines)

    p.start("frames", "Capturing screenshots")
    frames = fr.extract_frames(vid.video_path, vid.duration, os.path.join(workdir, "frames"))

    p.start("notes", "Writing notes")
    meta = {"title": vid.title, "channel": vid.channel, "url": vid.url,
            "description": vid.description, "chapters": vid.chapters}
    notes = make_notes(meta, blocks, frames, vid.duration, language=language, log=p)

    p.start("render", "Designing the PDF")
    name = slug(notes.overview.title)
    out = {"title": notes.overview.title,
           "pdf": render_pdf(notes, frames, meta, vid.duration, os.path.join(workdir, f"{name}.pdf"))}
    if pptx:
        out["pptx"] = render_pptx(notes, frames, meta, vid.duration, os.path.join(workdir, f"{name}.pptx"))

    with open(os.path.join(workdir, "notes.json"), "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "duration": vid.duration, "notes": notes.model_dump(),
                   "frames": [asdict(x) for x in frames]}, f, ensure_ascii=False, indent=1)
    p.callback(100.0, "Done")
    return out
