"""
QC GATE - checks the EXPORTED file itself (broadcast-style), run automatically by render.py after every final render.

  python qc.py <video.mp4> [--duration 13.1] [--lufs -14]

FAIL (must fix): wrong size/fps/codec/colour tags, length off by > 1 frame, audio/video length mismatch,
                 loudness off target by > 1 LU, true peak above -1.0 dBTP.
WARN (look at it): black frames, frozen picture, long silence, bitrate outside 6-30 Mbps.
Writes <video>.qc.md next to the file. Returns (passed, lines).
"""
import argparse
import json
import re
import subprocess
from pathlib import Path

STUDIO = Path.home() / "Documents" / "Reel Studio"
FF = "ffmpeg"
FP = "ffprobe"


def _spans(text, key):
    starts = [float(x) for x in re.findall(rf"{key}_start: ?([\d.]+)", text)]
    ends = [float(x) for x in re.findall(rf"{key}_end: ?([\d.]+)", text)]
    return [(a, ends[i] if i < len(ends) else None) for i, a in enumerate(starts)]


def check(video, duration=None, lufs=-14.0, planned_freezes=()):
    video = Path(video)
    j = json.loads(subprocess.run([FP, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)],
                                  capture_output=True, text=True).stdout)
    vs = next((s for s in j["streams"] if s["codec_type"] == "video"), None)
    au = next((s for s in j["streams"] if s["codec_type"] == "audio"), None)
    fails, warns, info = [], [], []
    if not vs:
        return False, ["FAIL no video stream"]

    def need(ok, msg):
        (info if ok else fails).append(msg)

    need((int(vs["width"]), int(vs["height"])) == (1080, 1920), f"size {vs['width']}x{vs['height']} (want 1080x1920)")
    num, den = (int(x) for x in vs["avg_frame_rate"].split("/"))
    need(den and abs(num / den - 30) < 0.01, f"frame rate {num / max(den, 1):.3f} (want 30)")
    need(vs["codec_name"] == "h264" and vs.get("profile") == "High", f"codec {vs['codec_name']} {vs.get('profile')} (want h264 High)")
    tags = (vs.get("pix_fmt"), vs.get("color_range"), vs.get("color_space"), vs.get("color_transfer"), vs.get("color_primaries"))
    need(tags == ("yuv420p", "tv", "bt709", "bt709", "bt709"), f"colour {'/'.join(str(t) for t in tags)} (want yuv420p/tv/bt709)")
    vdur = float(vs.get("duration") or j["format"]["duration"])
    if duration:
        need(abs(vdur - duration) <= 1 / 30 + 1e-3, f"length {vdur:.3f}s vs plan {duration:.3f}s")
    br = float(vs.get("bit_rate") or 0) / 1e6
    (info if 6 <= br <= 30 else warns).append(f"video bitrate {br:.1f} Mbps (6-30 is the Instagram sweet spot)")

    if au:
        adur = float(au.get("duration") or vdur)
        need(abs(adur - vdur) <= 0.1, f"audio {adur:.3f}s vs video {vdur:.3f}s")
        need(au["codec_name"] == "aac" and int(au["sample_rate"]) == 48000, f"audio {au['codec_name']} {au['sample_rate']} Hz")
        r = subprocess.run([FF, "-hide_banner", "-nostats", "-i", str(video), "-vn", "-af",
                            "ebur128=peak=true,silencedetect=noise=-50dB:d=1.0", "-f", "null", "-"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
        summ = r[r.rfind("Summary:"):] if "Summary:" in r else ""
        I = re.search(r"I:\s*(-?[\d.]+|-inf) LUFS", summ)
        P = re.search(r"Peak:\s*(-?[\d.]+|-inf) dBFS", summ)
        if I and I.group(1) != "-inf":
            need(abs(float(I.group(1)) - lufs) <= 1.0, f"loudness {float(I.group(1)):.1f} LUFS (target {lufs:g})")
        else:
            warns.append("audio is silent")
        if P and P.group(1) != "-inf":
            need(float(P.group(1)) <= -1.0, f"true peak {float(P.group(1)):.1f} dBTP (max -1.0)")
        for a, b in _spans(r, "silence"):
            warns.append(f"silence {a:.2f}-{(b if b is not None else vdur):.2f}s")
    else:
        warns.append("no audio track")

    r = subprocess.run([FF, "-hide_banner", "-nostats", "-i", str(video), "-an", "-vf",
                        "blackdetect=d=0.1:pix_th=0.10,freezedetect=n=0.002:d=0.6", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    for a, b in _spans(r, "black"):
        warns.append(f"black picture {a:.2f}-{b if b is not None else vdur:.2f}s")
    for a, b in _spans(r, "lavfi.freezedetect.freeze"):
        if not any(abs(a - f) < 0.3 for f in planned_freezes):
            warns.append(f"frozen picture {a:.2f}-{(b if b is not None else vdur):.2f}s (ok only if intended)")

    ok = not fails
    lines = [f"QC {'PASS' if ok else 'FAIL'} - {video.name}"] + [f"  FAIL {x}" for x in fails] + \
            [f"  WARN {x}" for x in warns] + [f"  ok   {x}" for x in info]
    video.with_suffix(".qc.md").write_text("\n".join(lines), encoding="utf-8")
    return ok, lines


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--duration", type=float)
    ap.add_argument("--lufs", type=float, default=-14.0)
    a = ap.parse_args()
    ok, lines = check(a.video, a.duration, a.lufs)
    print("\n".join(lines))
    raise SystemExit(0 if ok else 1)
