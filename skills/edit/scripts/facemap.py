"""
FACE MAP ("take geometry") - where the face is, over time, in a job's cut.mp4.

  python facemap.py <job> [--fps 3]

Uses the face detector built into Windows (face_detect.ps1, no downloads). HDR-safe.
Writes editor/public/jobs/<job>/faces.json and puts a smoothed track into edit.json:
  "faceTrack": [[t, cx, cy, w, h], ...]   (normalised 0..1; gaps < 1.5 s interpolated, longer gaps = no face)
render.py uses it to: keep captions/texts off the face, aim punch-ins at the face, warn about overlaps.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import hdr  # noqa: E402

STUDIO = Path.home() / "Documents" / "Reel Studio"
FF = "ffmpeg"
PS1 = str(Path(__file__).parent / "face_detect.ps1")


def detect(video, fps, tmp):
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    subprocess.run([FF, "-v", "error", "-i", str(video), "-vf", f"{hdr.vf(video)}fps={fps},scale=540:-2", "-q:v", "3",
                    str(tmp / "f_%05d.jpg")], check=True)
    out = tmp / "faces.json"
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", PS1, str(tmp), str(out)],
                   check=True, capture_output=True)
    raw = json.loads(out.read_text(encoding="utf-8-sig"))
    size = raw.pop("_size", {"w": 540, "h": 960})
    W, H = size["w"], size["h"]
    pts = []
    for name, faces in sorted(raw.items()):
        t = (int(Path(name).stem.split("_")[1]) - 1) / fps + 0.5 / fps
        if isinstance(faces, dict):
            faces = [faces]
        if faces:
            f = max(faces, key=lambda b: b["w"] * b["h"])  # the speaker = biggest face
            pts.append((round(t, 3), (f["x"] + f["w"] / 2) / W, (f["y"] + f["h"] / 2) / H, f["w"] / W, f["h"] / H))
        else:
            pts.append((round(t, 3), None, None, None, None))
    shutil.rmtree(tmp, ignore_errors=True)
    return pts


def smooth_track(pts, max_gap=1.5):
    t = np.array([p[0] for p in pts])
    have = np.array([p[1] is not None for p in pts])
    if not have.any():
        return []
    out = []
    vals = np.array([[p[1], p[2], p[3], p[4]] if p[1] is not None else [np.nan] * 4 for p in pts], float)
    idx = np.where(have)[0]
    for i in range(len(pts)):
        if have[i]:
            v = vals[i]
        else:
            prv = idx[idx < i]; nxt = idx[idx > i]
            if len(prv) and len(nxt) and t[nxt[0]] - t[prv[-1]] <= max_gap:
                a, b = prv[-1], nxt[0]
                k = (t[i] - t[a]) / (t[b] - t[a])
                v = vals[a] * (1 - k) + vals[b] * k
            else:
                continue
        out.append([float(t[i])] + [round(float(x), 4) for x in v])
    # light smoothing of the centre (3-sample median) - removes detector jitter
    if len(out) >= 3:
        arr = np.array(out)
        for c in (1, 2):
            arr[1:-1, c] = np.median(np.stack([arr[:-2, c], arr[1:-1, c], arr[2:, c]]), axis=0)
        out = [[round(float(x), 4) for x in r] for r in arr]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--fps", type=float, default=3)
    a = ap.parse_args()
    job = STUDIO / "editor" / "public" / "jobs" / a.job
    pts = detect(job / "cut.mp4", a.fps, job / "_faces_tmp")
    track = smooth_track(pts)
    (job / "faces.json").write_text(json.dumps({"raw": pts, "track": track}), encoding="utf-8")
    ep = job / "edit.json"
    e = json.loads(ep.read_text(encoding="utf-8"))
    e["faceTrack"] = track
    # spans > 1 s with NO face found: the detector misses side profiles / sunglasses / small faces, so these moments
    # are forced into the stills check (render.py) to be verified by eye
    gaps, st_ = [], None
    for k, p in enumerate(pts + [[pts[-1][0] + 1, 0.5] if pts else [0, 0.5]]):
        if p[1] is None and st_ is None:
            st_ = p[0]
        elif p[1] is not None and st_ is not None:
            if p[0] - st_ >= 1.0:
                gaps.append([round(st_, 2), round(p[0], 2)])
            st_ = None
    e["faceGaps"] = gaps
    ep.write_text(json.dumps(e, indent=1), encoding="utf-8")
    found = sum(1 for p in pts if p[1] is not None)
    if gaps:
        print(f"[face] WARN no face found in {', '.join(f'{x:.1f}-{y:.1f}s' for x, y in gaps)} - check those stills by eye "
              f"(side profile / sunglasses / far away), captions there use style defaults")
    if track:
        cy = np.array([r[2] for r in track]); h = np.array([r[4] for r in track])
        print(f"[face] face found in {found}/{len(pts)} samples; track covers {len(track)} samples; "
              f"face centre y {cy.min():.2f}-{cy.max():.2f}, face height {h.mean() * 100:.0f}% of frame")
    else:
        print(f"[face] no face found ({len(pts)} samples) - captions/graphics use style defaults")


if __name__ == "__main__":
    main()
