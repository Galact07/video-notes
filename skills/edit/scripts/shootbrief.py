"""
SHOOT BRIEF - tell the user exactly what to film so the edit can reach 10/10.

  python shootbrief.py --name gym_moody

Writes styles/<name>/shoot_brief.md and shoot_brief.jpg (reference stills, numbered).
"""
import argparse
import json
import subprocess
from pathlib import Path

STUDIO = Path.home() / "Documents" / "Reel Studio"
FFMPEG = "ffmpeg"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    a = ap.parse_args()
    d = STUDIO / "styles" / a.name
    p = json.loads((d / "preset.json").read_text(encoding="utf-8"))

    L = [f"# Shoot brief - {a.name}", "", p.get("notes", ""), "",
         f"**Final reel: ~{p['target_duration']} s, {len(p['shots'])} shots.** Film each shot as its own hold - "
         "longer than it appears in the edit, so there is room to pick the best moment.", "",
         "## Shot list", "", "| # | What to do | Framing | Film | In the edit |", "|---|---|---|---|---|"]
    for i, s in enumerate(p["shots"]):
        L.append(f"| {i + 1} | {s['desc']} | {s['framing']} | {s['hold']} | ~{s['dur']} s |")
    L += ["", "## Set-up checklist", ""]
    L += [f"- [ ] **{k.capitalize()}:** {v}" for k, v in p.get("shoot", {}).items()]
    L += ["", "## Before you send the files", "",
          "- [ ] Played back once: in focus, nothing blocking the frame, all shots there",
          "- [ ] Sent the ORIGINAL files (WhatsApp/Instagram compress video - use Google Drive, email-as-file or USB)",
          "", "Reference stills: shoot_brief.jpg (what each shot looked like in the reference)."]
    (d / "shoot_brief.md").write_text("\n".join(L), encoding="utf-8")

    stills = sorted(d.glob("ref_shot_*.jpg"))
    if stills:
        lst = d / "_l.txt"
        lst.write_text("\n".join(f"file '{s.as_posix()}'" for s in stills), encoding="utf-8")
        subprocess.run([FFMPEG, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf",
                        f"scale=270:480,tile={len(stills)}x1:padding=6:color=white", "-frames:v", "1", "-update", "1",
                        str(d / "shoot_brief.jpg")])
        lst.unlink()
    print("\n".join(L))


if __name__ == "__main__":
    main()
