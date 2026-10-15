"""Transcript from YouTube captions (fast) or Whisper speech-to-text (fallback)."""

from __future__ import annotations

import html
import os
import re
from dataclasses import dataclass


@dataclass
class Line:
    start: float
    text: str


def fmt_time(seconds: float) -> str:
    s = int(seconds)
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


_TS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})")


def _secs(stamp: str) -> float:
    h, m, s, ms = _TS.match(stamp).groups()
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def parse_vtt(path: str) -> list[Line]:
    """Parse a WebVTT file. YouTube auto-captions repeat each line across
    several "rolling" cues, so a line is kept only the first time it appears."""
    with open(path, encoding="utf-8") as f:
        blocks = f.read().replace("\r", "").split("\n\n")

    lines: list[Line] = []
    last = None
    for block in blocks:
        rows = block.strip().split("\n")
        idx = next((i for i, r in enumerate(rows) if "-->" in r), None)
        if idx is None:
            continue
        start = _secs(rows[idx].split("-->")[0].strip())
        for row in rows[idx + 1:]:
            text = html.unescape(re.sub(r"<[^>]+>", "", row)).strip()
            if text and text != last:
                lines.append(Line(start, text))
                last = text
    return lines


def transcribe_audio(video_path: str, log=lambda *a, **k: None) -> list[Line]:
    from faster_whisper import WhisperModel

    size = os.environ.get("WHISPER_MODEL", "small")
    log(f"Transcribing audio with Whisper ({size}); long videos take a while on CPU")
    model = WhisperModel(size, device="auto", compute_type="int8")
    segments, info = model.transcribe(video_path, vad_filter=True)
    out = []
    for seg in segments:
        out.append(Line(seg.start, seg.text.strip()))
        if info.duration:
            log(f"Transcribing audio… {fmt_time(seg.end)} / {fmt_time(info.duration)}",
                progress=seg.end / info.duration)
    return out


def to_blocks(lines: list[Line], window: float = 25.0) -> list[Line]:
    """Merge caption lines into ~25 second paragraphs; far fewer tokens than
    one timestamp per line, still precise enough to link back into the video."""
    blocks: list[Line] = []
    for ln in lines:
        if blocks and ln.start - blocks[-1].start < window:
            blocks[-1].text += " " + ln.text
        else:
            blocks.append(Line(ln.start, ln.text))
    return blocks
