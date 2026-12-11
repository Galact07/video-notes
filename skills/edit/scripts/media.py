"""
Bring outside media into the job so Remotion can use it (called by render.py before every check/render).

Any `src` in layouts / broll / images that is not already inside editor/public is copied to
editor/public/jobs/<job>/media/ and the path in edit.json is rewritten:
  - videos: HDR tone-mapped (iPhone), H.264 without B-frames (reliable frame lookup), 30 fps;
            b-roll additionally cropped to 9:16 1080x1920 and trimmed to what is used (+0.5 s)
  - images: copied as-is
Paths may be absolute or relative to Reel Studio (e.g. "broll/desk-work/typing.mp4").
"""
import hashlib
import shutil
import subprocess
from pathlib import Path

import hdr

STUDIO = Path.home() / "Documents" / "Reel Studio"
PUBLIC = STUDIO / "editor" / "public"
FF = "ffmpeg"
VIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}


def _resolve(p):
    q = Path(p)
    if q.is_absolute():
        return q
    if (PUBLIC / q).exists():
        return None  # already servable
    return STUDIO / q


def _convert(src, dst, broll, start=0.0, dur=None):
    vf = hdr.vf(src)
    if broll:
        vf += "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
    vf += "fps=30,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
    cmd = [FF, "-y", "-v", "error"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    if dur:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-i", str(src), "-vf", vf, "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", "-crf", "17", "-preset", "fast", "-g", "1", "-bf", "0",
            "-movflags", "+faststart", str(dst)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"media convert failed for {src}: {r.stderr[-600:]}")


def match_colour(clip, main, strength=0.7):
    """grade a converted b-roll clip toward the main footage (so cutaways don't jump in colour)"""
    import colormatch as cm
    ref = cm.sample(str(main), [], n=10)
    src = cm.sample(str(clip), [], n=6)
    if not ref or not src:
        return False
    apply, _ = cm.build_transfer(src, ref, strength)
    cube = clip.with_suffix(".cube")
    cm.write_cube(apply, cube)
    tmp = clip.with_name(clip.stem + "_m.mp4")
    r = subprocess.run([FF, "-y", "-v", "error", "-i", clip.name, "-vf", f"lut3d=file={cube.name}:interp=tetrahedral,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",  "-crf", "17", "-preset", "fast", "-g", "1", "-bf", "0", "-movflags", "+faststart",
                        tmp.name], capture_output=True, text=True, cwd=str(clip.parent))
    if r.returncode:
        return False
    tmp.replace(clip)
    cube.unlink(missing_ok=True)
    return True


def localize(plan, job):
    out = PUBLIC / "jobs" / job / "media"
    notes = []
    groups = [("broll", plan.get("broll", [])), ("layouts", plan.get("layouts", [])), ("images", plan.get("images", []))]
    for kind, items in groups:
        for it in items:
            if not it.get("src"):
                continue
            src = _resolve(it["src"])
            if src is None:
                continue
            if not src.exists():
                raise SystemExit(f"{kind}: file not found: {it['src']}")
            out.mkdir(parents=True, exist_ok=True)
            is_vid = src.suffix.lower() in VIDEO
            if kind == "broll" and is_vid:
                start = max(0.0, float(it.get("from", 0)))
                dur = float(it["end"]) - float(it["start"]) + 0.5
                main_fp = PUBLIC / plan["video"]
                main_fp = f"{main_fp.stat().st_mtime_ns}" if main_fp.exists() else ""   # re-match when the main footage is re-graded
                key = hashlib.md5(f"{src}|{start}|{dur}|{main_fp}".encode()).hexdigest()[:8]
                dst = out / f"{src.stem}_{key}.mp4"
                if not dst.exists():
                    _convert(src, dst, broll=True, start=start, dur=dur)
                    main = PUBLIC / plan["video"]
                    if it.get("matchColour", True) and main.exists() and match_colour(dst, main):
                        notes.append(f"broll: {src.name} colour-matched to the main footage")
                it["from"] = 0  # trimmed file starts at the wanted moment
            elif is_vid:
                key = hashlib.md5(str(src).encode()).hexdigest()[:8]
                dst = out / f"{src.stem}_{key}.mp4"
                if not dst.exists():
                    _convert(src, dst, broll=False)
            else:
                dst = out / src.name
                if not dst.exists():
                    shutil.copyfile(src, dst)
            it["src"] = dst.relative_to(PUBLIC).as_posix()
            notes.append(f"{kind}: {src.name} -> {it['src']}" + (" (HDR tone-mapped)" if hdr.is_hdr(str(src)) else ""))
    return plan, notes
