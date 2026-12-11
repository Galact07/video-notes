"""
STYLE CARD - one compact summary of a reference reel, built from its /watch --quick analysis.
Replaces reading the whole report + dozens of images: Claude reads STYLE_CARD.md and looks at TWO images.

  python style_card.py <reference analysis dir> [--video <reference.mp4>]

Writes in the analysis dir:
  STYLE_CARD.json   numbers (rhythm, cuts, beats, zooms, look, loudness)
  STYLE_CARD.md     the same, readable, + the decisions Claude fills in after looking at the images
  STYLE_LOOK.jpg    3 frames (20% / 50% / 80%) - colour, framing, caption font/size/position
  STYLE_TRANSITIONS.jpg  the transition strips stacked (max 12 cuts) - how each cut is made
"""
import argparse
import json
import subprocess
from pathlib import Path

import numpy as np

STUDIO = Path.home() / "Documents" / "Reel Studio"
FF = "ffmpeg"


def build(adir, video=None):
    adir = Path(adir)
    r = json.loads((adir / "report.json").read_text(encoding="utf-8"))
    meta, cuts, au, ld = r["meta"], r["cuts"], r.get("audio") or {}, r.get("loudness") or {}
    dur = meta["duration"]
    lens = [e - s for s, e in cuts] or [dur]
    scan = r.get("scan") or []
    starts = [round(s, 3) for s, _ in cuts[1:]]
    thirds = [[e - s for s, e in cuts if a <= s < b] for a, b in [(0, dur / 3), (dur / 3, 2 * dur / 3), (2 * dur / 3, dur + 1)]]
    words = (r.get("transcript") or {}).get("words") or []
    card = {
        "reference": meta.get("name"), "duration": round(dur, 2), "fps": meta.get("fps"),
        "shots": len(lens), "avg_shot": round(float(np.mean(lens)), 2), "median_shot": round(float(np.median(lens)), 2),
        "cuts_per_min": round(60 * (len(lens) - 1) / dur, 1),
        "pacing_thirds": [round(float(np.mean(x)), 2) if x else None for x in thirds],
        "cut_times": starts, "first_change": starts[0] if starts else None,
        "punches": [{"t": p["t"], "pct": p["scale_change_pct"]} for p in r.get("punches", [])],
        "zooms": [{"start": z["start"], "end": z["end"], "type": z["type"], "pct": z["amount_pct"], "speed": z["speed"]}
                  for z in r.get("zooms", [])],
        "tempo_bpm": au.get("tempo_bpm"), "strong_hits": au.get("strong_hits", []),
        "cuts_on_beat_pct": au.get("cuts_on_beat_pct"), "cuts_with_hit_pct": au.get("cuts_with_sfx_hit_pct"),
        "loudness_lufs": ld.get("integrated_lufs"),
        "look": {k: round(float(np.mean([s[k] for s in scan])), 0) for k in ("bright", "contrast", "sat")} if scan else {},
        "palette": [p["hex"] for p in r.get("palette", [])],
        "speech": bool(words), "words_per_min": (r.get("speech") or {}).get("words_per_min"),
    }
    (adir / "STYLE_CARD.json").write_text(json.dumps(card, indent=1), encoding="utf-8")

    # ---- two images
    v = Path(video) if video else None
    if v and v.exists():
        args, fl = [], []
        for i, f in enumerate((0.2, 0.5, 0.8)):
            args += ["-ss", f"{dur * f:.2f}", "-i", str(v)]
            fl.append(f"[{i}:v]scale=360:-2,setsar=1[f{i}]")
        subprocess.run([FF, "-y", "-v", "error", *args, "-filter_complex", ";".join(fl) + ";[f0][f1][f2]hstack=3",
                        "-frames:v", "1", "-q:v", "3", str(adir / "STYLE_LOOK.jpg")], capture_output=True)
    strips = sorted((adir / "transitions").glob("cut_*.jpg"))
    if strips:
        pick = [strips[int(i)] for i in np.linspace(0, len(strips) - 1, min(12, len(strips))).round()]
        lst = adir / "_strips.txt"
        lst.write_text("\n".join(f"file '{p.as_posix()}'" for p in pick), encoding="utf-8")
        subprocess.run([FF, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf",
                        f"scale=1100:-2,tile=1x{len(pick)}:padding=6", "-frames:v", "1", "-q:v", "4",
                        str(adir / "STYLE_TRANSITIONS.jpg")], capture_output=True)
        lst.unlink(missing_ok=True)

    lk = card["look"]
    L = [f"# Style card - {card['reference']}", "",
         f"- {card['duration']}s, {card['shots']} shots, avg {card['avg_shot']}s (median {card['median_shot']}s), "
         f"{card['cuts_per_min']} cuts/min; pacing start/mid/end {card['pacing_thirds']}",
         f"- First change at {card['first_change']}s (hook)" if card["first_change"] is not None else "- Single shot",
         f"- Cut times: {', '.join(f'{t:.2f}' for t in starts) or '-'}",
         f"- Music: ~{card['tempo_bpm']} BPM, cuts on beat {card['cuts_on_beat_pct']}%, cuts on a hit {card['cuts_with_hit_pct']}%",
         f"- Strong hits: {', '.join(f'{t:.2f}' for t in card['strong_hits'][:24]) or '-'}",
         f"- Punch-in cuts: {', '.join('{:.2f} ({:+}%)'.format(p['t'], p['pct']) for p in card['punches']) or '-'}",
         f"- Zoom moves: {', '.join('{:.1f}-{:.1f} {} {:+}% {}'.format(z['start'], z['end'], z['type'], z['pct'], z['speed']) for z in card['zooms']) or '-'}",
         f"- Look: brightness {lk.get('bright')}, contrast {lk.get('contrast')}, saturation {lk.get('sat')}; palette {' '.join(card['palette'])}",
         f"- Loudness {card['loudness_lufs']} LUFS; speech: {'yes, ' + str(card['words_per_min']) + ' wpm' if card['speech'] else 'no'}",
         "", "## Look at (the only two images needed)",
         f"- {adir / 'STYLE_LOOK.jpg'}  (colour, framing, caption font / size / position / case)",
         f"- {adir / 'STYLE_TRANSITIONS.jpg'}  (one row per cut: how it is made - hard cut, punch, whip, zoom-blur, flash...)",
         "", "## Decisions (fill in after looking - this is the creative brief)",
         "- Transitions per cut:", "- Caption style (font, weight, size, colour, highlight, position, animation):",
         "- Text / graphics:", "- Colour mood + grain/vignette/letterbox:", "- Music & SFX:", "- Ending:"]
    (adir / "STYLE_CARD.md").write_text("\n".join(L), encoding="utf-8")
    return card, L


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("adir")
    ap.add_argument("--video", default="")
    a = ap.parse_args()
    print("\n".join(build(a.adir, a.video or None)[1]))
