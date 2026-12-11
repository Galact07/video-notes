"""
Shared shot-list model for MULTI-CLIP montage reels (travel, trek, food, gym...).

raw/<job>/shots.json:
{
  "clips_dir": "raw/<job>/clips",          # relative to Reel Studio (or absolute)
  "shots": [
    {"clip": "IMG_0012.mp4", "in": 2.0, "out": 4.6,
     "speed": 1.0,                          # constant speed (0.25-4). Ignored if "ramp" is given
     "ramp": [[0, 1.0], [1.2, 0.3], [2.2, 1.0]],   # speed ramp: [input-seconds-from-in, speed] keyframes (linear between)
     "smooth": true,                        # optical-flow frame interpolation for slow parts (auto when speed < 0.7)
     "stab": true,                          # stabilise this shot (vidstab, 2-pass)
     "cropX": 0.5, "cropY": 0.5,            # focus point when the clip must be cropped to 9:16
     "zoom": 1.0,                           # extra static crop-in (1.1 = 10% tighter) - also hides stabilisation edges
     "audio": 0.0,                          # natural sound level under the music (0 = silent)
     "freeze": 0.0,                         # hold the last frame this many seconds
     "transition": "cut"                    # INTO this shot: "cut" | "dissolve:0.4" | "xfade:<ffmpeg xfade name>:<dur>"
    }
  ]
}
Remotion effects (zoom-blur, whip, flash...) go on hard cuts in edit.json; xfade transitions are baked by montage.py.
"""
import json
from pathlib import Path

import numpy as np

STUDIO = Path.home() / "Documents" / "Reel Studio"


def load(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    cd = Path(d.get("clips_dir", "."))
    if not cd.is_absolute():
        cd = STUDIO / cd
    d["_clips_dir"] = cd
    return d


def clip_path(d, shot):
    p = Path(shot["clip"])
    return p if p.is_absolute() else d["_clips_dir"] / p


def speed_at(shot, t):
    """speed at input time t (seconds from the in point)"""
    r = shot.get("ramp")
    if not r:
        return float(shot.get("speed", 1.0))
    ts = [p[0] for p in r]
    ss = [p[1] for p in r]
    return float(np.interp(t, ts, ss))


def remap_nodes(shot, step=0.1):
    """piecewise-linear map input-time -> output-time (integral of 1/speed). Returns [(t_in, t_out)]"""
    L = shot["out"] - shot["in"]
    fine = np.arange(0, L + 1e-9, 1 / 240)
    if fine[-1] < L:
        fine = np.append(fine, L)
    inv = 1 / np.maximum([speed_at(shot, t) for t in fine], 0.05)
    out = np.concatenate([[0], np.cumsum((inv[1:] + inv[:-1]) / 2 * np.diff(fine))])
    nodes = np.arange(0, L + 1e-9, step)
    if nodes[-1] < L - 1e-6:
        nodes = np.append(nodes, L)
    return [(float(t), float(np.interp(t, fine, out))) for t in nodes]


def out_len(shot):
    """seconds on screen (before freeze / transition overlap)"""
    if shot.get("ramp"):
        return remap_nodes(shot)[-1][1]
    return (shot["out"] - shot["in"]) / float(shot.get("speed", 1.0))


def transition(shot):
    """-> (kind, xfade_name, dur)  kind in cut|xfade"""
    t = shot.get("transition", "cut") or "cut"
    if t == "cut":
        return "cut", None, 0.0
    parts = t.split(":")
    if parts[0] == "dissolve":
        return "xfade", "fade", float(parts[1]) if len(parts) > 1 else 0.4
    if parts[0] == "xfade":
        return "xfade", parts[1], float(parts[2]) if len(parts) > 2 else 0.35
    raise ValueError(f"unknown transition {t}")


def timeline(d):
    """output start/end of every shot, accounting for freezes and xfade overlaps"""
    t, rows = 0.0, []
    for i, s in enumerate(d["shots"]):
        kind, _, dur = transition(s) if i else ("cut", None, 0.0)
        start = t - dur if kind == "xfade" else t
        length = out_len(s) + float(s.get("freeze", 0))
        rows.append({"i": i, "start": round(start, 3), "end": round(start + length, 3), "len": round(length, 3),
                     "kind": kind, "xdur": dur})
        t = start + length
    return rows
