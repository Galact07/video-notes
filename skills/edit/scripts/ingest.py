"""
INGEST - scan a folder of clips (montage reels) and shortlist the best moments.

  python ingest.py raw/<job>/clips [--window 2.5]

Per clip: resolution, fps, orientation, audio, length; per moment: sharpness, shake, motion.
Writes next to the folder:
  clips.md           table + best windows per clip (sharp, steady, with some life in it) + warnings
  clips.json         all numbers
  clips_sheet_NN.jpg one row per clip: 6 evenly spaced thumbnails labelled  <clip#> <time>
"""
import argparse
import json
import subprocess
from importlib import util
from pathlib import Path

import numpy as np
import sys
sys.path.insert(0, str(Path(__file__).parent))

STUDIO = Path.home() / "Documents" / "Reel Studio"
FF = "ffmpeg"
FP = "ffprobe"
EXT = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts"}
_spec = util.spec_from_file_location("an", str(Path.home() / ".claude/skills/watch/scripts/analyze.py"))
AN = util.module_from_spec(_spec)
_spec.loader.exec_module(AN)


def probe(p):
    j = json.loads(subprocess.run([FP, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(p)],
                                  capture_output=True, text=True).stdout)
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    w, h = int(v["width"]), int(v["height"])
    for sd in v.get("side_data_list", []) or []:
        if abs(int(sd.get("rotation", 0))) in (90, 270):
            w, h = h, w
    n, d = (v.get("avg_frame_rate") or "30/1").split("/")
    return {"w": w, "h": h, "fps": round(float(n) / float(d), 2) if float(d) else 30,
            "dur": round(float(j["format"]["duration"]), 2),
            "audio": any(s["codec_type"] == "audio" for s in j["streams"])}


def frames(p, fps, w, h):
    import hdr
    raw = subprocess.run([FF, "-v", "error", "-i", str(p), "-vf", f"{hdr.vf(p)}fps={fps},scale={w}:{h}", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    k = len(raw) // (w * h * 3)
    return np.frombuffer(raw[:k * w * h * 3], np.uint8).reshape(k, h, w, 3)


def shift(a, b):
    F = np.fft.fft2(a) * np.conj(np.fft.fft2(b))
    r = np.fft.ifft2(F / (np.abs(F) + 1e-9)).real
    dy, dx = np.unravel_index(np.argmax(r), r.shape)
    if dy > a.shape[0] // 2: dy -= a.shape[0]
    if dx > a.shape[1] // 2: dx -= a.shape[1]
    return dx, dy


def analyse(p, meta, sps=5):
    W = 120
    H = int(round(W * meta["h"] / meta["w"] / 2) * 2)
    fr = frames(p, sps, W, H)
    g = fr.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    sharp = np.array([(-4 * x[1:-1, 1:-1] + x[:-2, 1:-1] + x[2:, 1:-1] + x[1:-1, :-2] + x[1:-1, 2:]).var() for x in g])
    motion = np.concatenate([[0], np.abs(np.diff(g, axis=0)).mean((1, 2))])
    sh = np.array([shift(g[i - 1], g[i]) if i else (0, 0) for i in range(len(g))], float)
    path = np.cumsum(sh, axis=0)
    k = max(1, sps // 2)
    smooth = np.array([path[max(0, i - k):i + k + 1].mean(0) for i in range(len(path))])
    shake = np.linalg.norm(path - smooth, axis=1)  # jitter around the intended camera move
    return {"t": (np.arange(len(g)) / sps).round(2).tolist(), "sharp": sharp.round(1).tolist(),
            "motion": motion.round(2).tolist(), "shake": shake.round(2).tolist(),
            "bright": g.mean((1, 2)).round(1).tolist()}, fr


def best_windows(m, win, sps=5, n=3):
    s = np.array(m["sharp"]); sh = np.array(m["shake"]); mo = np.array(m["motion"])
    if len(s) < 2:
        return []
    z = lambda x: (x - np.median(x)) / (np.percentile(x, 90) - np.percentile(x, 10) + 1e-6)
    score = z(s) - 1.2 * z(sh) + 0.4 * np.clip(z(mo), -1, 1)   # sharp, steady, some life
    L = max(1, int(win * sps))
    if len(score) <= L:
        return [(0.0, round(len(score) / sps, 2), round(float(score.mean()), 2))]
    roll = np.convolve(score, np.ones(L) / L, mode="valid")
    out, used = [], np.zeros(len(roll), bool)
    for i in np.argsort(roll)[::-1]:
        if used[i]:
            continue
        out.append((round(i / sps, 2), round((i + L) / sps, 2), round(float(roll[i]), 2)))
        used[max(0, i - L):i + L] = True
        if len(out) >= n:
            break
    return sorted(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--window", type=float, default=2.5)
    a = ap.parse_args()
    folder = Path(a.folder)
    if not folder.is_absolute():
        folder = STUDIO / folder
    clips = sorted(p for p in folder.iterdir() if p.suffix.lower() in EXT)
    rows, data, thumbs = [], {}, []
    for ci, p in enumerate(clips, 1):
        meta = probe(p)
        m, fr = analyse(p, meta)
        wins = best_windows(m, a.window)
        warn = []
        if min(meta["w"], meta["h"]) < 1080:
            warn.append(f"low-res {meta['w']}x{meta['h']}")
        if meta["w"] > meta["h"]:
            warn.append("horizontal - will be cropped to 9:16 (set cropX)")
        if np.median(m["shake"]) > 1.2:
            warn.append(f"shaky (median {np.median(m['shake']):.1f}) - use stab")
        import hdr
        if hdr.is_hdr(str(p)):
            warn.append(f"HDR ({hdr.is_hdr(str(p)).upper()}) - auto tone-mapped to SDR")
        if meta["fps"] >= 50:
            warn.append(f"{meta['fps']:g} fps - REAL slow motion down to {30 / meta['fps']:.2g}x (no invented frames)")
        if np.median(m["bright"]) < 50:
            warn.append("dark")
        data[p.name] = {"n": ci, **meta, "best": wins, "metrics": m, "warnings": warn}
        rows.append((ci, p.name, meta, wins, warn, float(np.median(m["shake"]))))
        idx = np.linspace(0, len(fr) - 1, 6).round().astype(int) if len(fr) else []
        tiles = []
        for i in idx:
            t = fr[i].copy()
            t = np.pad(t, ((0, 0), (0, max(0, 120 - t.shape[1])), (0, 0)))[:, :120]
            canvas = np.zeros((214, 120, 3), np.uint8)
            hh = min(214, t.shape[0])
            canvas[(214 - hh) // 2:(214 - hh) // 2 + hh] = t[:hh]
            tiles.append(AN.draw_label(canvas, f"{ci} {i / 5:.1f}", scale=1))
        if tiles:
            thumbs.append(np.hstack([np.pad(x, ((2, 2), (2, 2), (0, 0))) for x in tiles]))

    out = folder.parent
    for k in range(0, len(thumbs), 8):
        img = np.vstack(thumbs[k:k + 8])
        subprocess.run([FF, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{img.shape[1]}x{img.shape[0]}",
                        "-i", "-", "-update", "1", "-q:v", "3", str(out / f"clips_sheet_{k // 8 + 1:02d}.jpg")],
                       input=np.ascontiguousarray(img).tobytes())
    L = [f"# Clips - {folder.name} ({len(clips)} files)", "",
         "| # | clip | res | fps | len | audio | shake | best windows (start-end, score) | warnings |",
         "|---|---|---|---|---|---|---|---|---|"]
    for ci, name, meta, wins, warn, shk in rows:
        L.append(f"| {ci} | {name} | {meta['w']}x{meta['h']} | {meta['fps']} | {meta['dur']}s | {'yes' if meta['audio'] else '-'} | "
                 f"{shk:.1f} | {'; '.join(f'{w[0]}-{w[1]} ({w[2]:+.1f})' for w in wins)} | {', '.join(warn)} |")
    L += ["", "Sheets: clips_sheet_NN.jpg (one row per clip, label = clip# time)."]
    (out / "clips.md").write_text("\n".join(L), encoding="utf-8")
    (out / "clips.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
