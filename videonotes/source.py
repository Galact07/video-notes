"""Get the video (and captions, when YouTube has them) onto disk."""

from __future__ import annotations

import glob
import os
import subprocess
from dataclasses import dataclass, field


@dataclass
class VideoSource:
    title: str
    video_path: str
    duration: float
    url: str | None = None  # set for YouTube, used for clickable timestamps
    channel: str = ""
    description: str = ""
    chapters: list[dict] = field(default_factory=list)  # [{"title", "start_time"}]
    subtitle_path: str | None = None


def probe_duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", path],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out)


def from_file(path: str, title: str | None = None) -> VideoSource:
    name = title or os.path.splitext(os.path.basename(path))[0].removeprefix("upload_").replace("_", " ")
    return VideoSource(title=name, video_path=path, duration=probe_duration(path))


def _pick_caption_lang(info: dict) -> tuple[str | None, bool]:
    """Best caption track: human-made in the video's language, then English,
    then YouTube's auto captions. Returns (lang_key, is_automatic)."""
    lang = (info.get("language") or "").split("-")[0]
    manual = {k: v for k, v in (info.get("subtitles") or {}).items() if k != "live_chat"}
    auto = info.get("automatic_captions") or {}

    def first(keys, pred):
        return next((k for k in keys if pred(k)), None)

    if lang:
        if k := first(manual, lambda k: k.split("-")[0] == lang):
            return k, False
    if k := first(manual, lambda k: k.startswith("en")):
        return k, False
    if k := first(auto, lambda k: k.endswith("-orig")):
        return k, True
    if lang and lang in auto:
        return lang, True
    if "en" in auto:
        return "en", True
    return None, False


def from_youtube(url: str, workdir: str, log=lambda *a, **k: None) -> VideoSource:
    import yt_dlp

    base = {"quiet": True, "no_warnings": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(base) as ydl:
        info = ydl.extract_info(url, download=False)

    lang, is_auto = _pick_caption_lang(info)
    log(f"Downloading video ({'captions: ' + lang if lang else 'no captions, will transcribe audio'})")

    opts = {
        **base,
        # 720p is sharp enough to read slides and code; bigger just slows things down.
        "format": "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720]/bv*[height<=720]+ba/b",
        "merge_output_format": "mp4",
        "outtmpl": os.path.join(workdir, "video.%(ext)s"),
    }
    if lang:
        opts.update({
            "writesubtitles": not is_auto,
            "writeautomaticsub": is_auto,
            "subtitleslangs": [lang],
            "subtitlesformat": "vtt",
        })
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])

    videos = [p for p in glob.glob(os.path.join(workdir, "video.*"))
              if not p.endswith((".vtt", ".part", ".ytdl"))]
    if not videos:
        raise RuntimeError("Video download failed")
    subs = glob.glob(os.path.join(workdir, "video*.vtt"))

    return VideoSource(
        title=info.get("title") or "Untitled video",
        video_path=videos[0],
        duration=float(info.get("duration") or probe_duration(videos[0])),
        url=info.get("webpage_url") or url,
        channel=info.get("channel") or info.get("uploader") or "",
        description=info.get("description") or "",
        chapters=[{"title": c["title"], "start_time": c["start_time"]}
                  for c in (info.get("chapters") or [])],
        subtitle_path=subs[0] if subs else None,
    )
