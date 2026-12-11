"""
B-ROLL INDEX - catalogue Reel Studio/broll/** so clips can be picked by meaning.

  python broll_index.py                         # (re)scan; keeps existing descriptions
  python broll_index.py --describe "3=hands typing on laptop, night, warm lamp" --describe "7=..."

Writes broll/INDEX.json, broll/INDEX.md and broll/INDEX_sheet_NN.jpg (one row per clip, 4 frames, label = id time).
Descriptions are written by Claude after looking at the sheet (what is in the clip, mood, light, motion).
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import hdr  # noqa: E402
import ingest  # noqa: E402

STUDIO = Path.home() / "Documents" / "Reel Studio"
BROLL = STUDIO / "broll"
FF = "ffmpeg"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--describe", action="append", default=[], help='"<id>=<description>"')
    a = ap.parse_args()
    idx_path = BROLL / "INDEX.json"
    old = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else {"clips": []}
    by_file = {c["file"]: c for c in old["clips"]}

    if a.describe:
        by_id = {c["id"]: c for c in old["clips"]}
        for d in a.describe:
            k, v = d.split("=", 1)
            by_id[int(k)]["desc"] = v.strip()
        idx_path.write_text(json.dumps(old, indent=1), encoding="utf-8")
        write_md(old)
        print(f"[broll] {len(a.describe)} descriptions saved")
        return

    files = sorted(p for p in BROLL.rglob("*") if p.suffix.lower() in ingest.EXT)
    clips, rows = [], []
    next_id = max([c["id"] for c in old["clips"]] or [0]) + 1
    for p in files:
        rel = p.relative_to(STUDIO).as_posix()
        prev = by_file.get(rel)
        meta = ingest.probe(p)
        m, fr = ingest.analyse(p, meta)
        best = ingest.best_windows(m, 2.5, n=1)
        c = {"id": prev["id"] if prev else next_id, "file": rel, "folder": p.parent.name,
             "len": meta["dur"], "res": f"{meta['w']}x{meta['h']}",
             "orient": "vertical" if meta["h"] > meta["w"] else "horizontal", "hdr": hdr.is_hdr(str(p)) or "",
             "shake": round(float(np.median(m["shake"])), 1) if m["shake"] else 0,
             "best": list(best[0][:2]) if best else [0, min(2.5, meta["dur"])],
             "desc": prev.get("desc", "") if prev else ""}
        if not prev:
            next_id += 1
        clips.append(c)
        idx = np.linspace(0, len(fr) - 1, 4).round().astype(int) if len(fr) else []
        tiles = []
        for i in idx:
            t = fr[i]
            canvas = np.zeros((214, 120, 3), np.uint8)
            hh, ww = min(214, t.shape[0]), min(120, t.shape[1])
            canvas[(214 - hh) // 2:(214 - hh) // 2 + hh, :ww] = t[:hh, :ww]
            tiles.append(ingest.AN.draw_label(canvas, f"{c['id']} {i / 5:.1f}", scale=1))
        if tiles:
            rows.append(np.hstack([np.pad(x, ((2, 2), (2, 2), (0, 0))) for x in tiles]))
    clips.sort(key=lambda c: c["id"])
    data = {"clips": clips}
    idx_path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    for old_sheet in BROLL.glob("INDEX_sheet_*.jpg"):
        old_sheet.unlink()
    for k in range(0, len(rows), 10):
        img = np.vstack(rows[k:k + 10])
        subprocess.run([FF, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{img.shape[1]}x{img.shape[0]}",
                        "-i", "-", "-update", "1", "-q:v", "3", str(BROLL / f"INDEX_sheet_{k // 10 + 1:02d}.jpg")],
                       input=np.ascontiguousarray(img).tobytes())
    write_md(data)
    missing = [c["id"] for c in clips if not c["desc"]]
    print(f"[broll] {len(clips)} clips indexed" + (f"; NEED DESCRIPTIONS: ids {missing} (look at INDEX_sheet_*.jpg)" if missing else ""))


def write_md(data):
    L = ["# B-roll index", "", "| id | folder | file | len | res | best | shake | HDR | what's in it |", "|---|---|---|---|---|---|---|---|---|"]
    for c in data["clips"]:
        L.append(f"| {c['id']} | {c['folder']} | {Path(c['file']).name} | {c['len']}s | {c['res']} | {c['best'][0]}-{c['best'][1]}s | "
                 f"{c['shake']} | {c['hdr']} | {c['desc'] or '(not described yet)'} |")
    L += ["", "Use in edit.json: \"broll\": [{\"start\": 3.2, \"end\": 5.0, \"src\": \"<file>\", \"from\": <best start>, \"transition\": \"cut\"}]"]
    (BROLL / "INDEX.md").write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    main()
