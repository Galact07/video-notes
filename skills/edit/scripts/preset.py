"""
STYLE PRESETS - save a reference's editing style once, re-apply it to any new clip in seconds.

  python preset.py save  --name gym_moody --ref references/gym_ref --job body
  python preset.py apply --name gym_moody --job <newjob>
  python preset.py list

save  : reads the reference's /watch analysis + the APPROVED edit.json of a job and writes
        styles/<name>/preset.json (+ music file, reference stills). Edit "shots"/"notes" in preset.json by hand.
apply : fills edit.json of <newjob> (needs prepare.py done -> duration + cuts) with the style:
        transitions at every cut (auto-shortened on short shots), push-in pattern, music, finishing look.
Colour is NOT in the preset as numbers - run colormatch.py against the preset's reference video (preset["ref_video"]).
"""
import argparse
import json
import shutil
import subprocess
from pathlib import Path

STUDIO = Path.home() / "Documents" / "Reel Studio"
STYLES = STUDIO / "styles"
JOBS = STUDIO / "editor" / "public" / "jobs"
FFMPEG = "ffmpeg"


def save(a):
    ref = STUDIO / a.ref
    rep = json.loads((ref / "analysis" / "report.json").read_text(encoding="utf-8"))
    ed = json.loads((JOBS / a.job / "edit.json").read_text(encoding="utf-8"))
    out = STYLES / a.name
    out.mkdir(parents=True, exist_ok=True)

    fx = ed.get("fx", [])
    tin = next((f for f in fx if f["type"] == "zoomBlurIn" and "dur" not in f), {"type": "zoomBlurIn"})
    tout = next((f for f in fx if f["type"] == "zoomBlurOut" and "dur" not in f), {"type": "zoomBlurOut"})
    short_in = min([f.get("dur", 0.3) for f in fx if f["type"] == "zoomBlurIn"] or [0.16])
    short_out = min([f.get("dur", 0.25) for f in fx if f["type"] == "zoomBlurOut"] or [0.14])
    opening = next((f for f in fx if f["type"] == "focusIn" and f["t"] < 0.05), None)

    music = ed.get("music")
    music_file = None
    if music:
        src = STUDIO / "editor" / "public" / music["src"]
        music_file = "music" + src.suffix
        shutil.copyfile(src, out / music_file)

    au = rep.get("audio", {})
    preset = {
        "name": a.name,
        "ref_video": str((ref / "source.mp4").relative_to(STUDIO)).replace("\\", "/"),
        "target_duration": round(rep["meta"]["duration"], 2),
        "cut_times": ed.get("cuts", []),            # where the approved edit cut (all on music hits)
        "music": {**({k: v for k, v in music.items() if k != "src"} if music else {}), "file": music_file,
                  "hits": au.get("strong_hits", []), "beats": au.get("beat_times", []), "bpm": au.get("tempo_bpm")},
        "opening": opening,
        "transition": {"out": {k: v for k, v in tout.items() if k != "t"}, "in": {k: v for k, v in tin.items() if k != "t"},
                       "short_shot_s": 1.0, "short_out_dur": short_out, "short_in_dur": short_in},
        "push_ins": [{"to": z["to"], "y": z.get("y", 0.4), "ease": z.get("ease", "linear")} for z in ed.get("zooms", [])],
        "finish": {k: v for k, v in (ed.get("grade") or {}).items() if k in ("vignette", "grain")},
        "captions": ed.get("captions"),
        "videoVolume": ed.get("videoVolume", 1),
        "shots": [],   # filled in by hand: [{"desc": "...", "dur": 1.9, "framing": "..."}]
        "shoot": {},   # filled in by hand: camera / light / background guidance
        "notes": "",
    }
    (out / "preset.json").write_text(json.dumps(preset, indent=1), encoding="utf-8")
    # reference stills: middle of each reference shot, for the shoot brief
    for i, (s, e) in enumerate(rep["cuts"]):
        subprocess.run([FFMPEG, "-y", "-v", "error", "-ss", f"{(s + e) / 2:.2f}", "-i", str(ref / "source.mp4"),
                        "-frames:v", "1", "-vf", "scale=270:-2", str(out / f"ref_shot_{i + 1}.jpg")])
    print(f"[preset] saved {out / 'preset.json'} - now fill in 'shots', 'shoot', 'notes'")


def apply(a):
    p = json.loads((STYLES / a.name / "preset.json").read_text(encoding="utf-8"))
    job = JOBS / a.job
    ep = job / "edit.json"
    e = json.loads(ep.read_text(encoding="utf-8"))
    D, cuts = e["duration"], e.get("cuts", [])
    bounds = [0.0] + cuts + [D]
    lens = [b - a_ for a_, b in zip(bounds, bounds[1:])]
    spans = [(x["start"], x["end"]) for x in e["shots"]] if e.get("shots") else list(zip(bounds, bounds[1:]))
    tr = p["transition"]

    fx = []
    if p.get("opening"):
        fx.append({**p["opening"], "t": 0.0})
    for i, c in enumerate(cuts):
        o, n = dict(tr["out"]), dict(tr["in"])
        if lens[i] < tr["short_shot_s"]:
            o["dur"] = tr["short_out_dur"]
        if lens[i + 1] < tr["short_shot_s"]:
            n["dur"] = tr["short_in_dur"]
        fx += [{**o, "t": c}, {**n, "t": c}]
    zooms = []
    for i, (s, en) in enumerate(spans):
        if i == 0 and p.get("opening"):
            continue  # opening shot holds still while it racks focus
        pat = p["push_ins"][(i - 1) % len(p["push_ins"])] if p["push_ins"] else None
        if pat:
            zooms.append({"start": round(s, 3), "end": round(en, 3), "from": 1.0, **pat})
    e["fx"], e["zooms"] = fx, zooms
    if p["music"].get("file"):
        shutil.copyfile(STYLES / a.name / p["music"]["file"], job / p["music"]["file"])
        m = {k: v for k, v in p["music"].items() if k not in ("file", "hits", "beats", "bpm")}
        e["music"] = {**m, "src": f"jobs/{a.job}/{p['music']['file']}"}
    e["grade"] = {**(e.get("grade") or {}), **p.get("finish", {})}
    if p.get("captions") is not None or "captions" not in e:
        e["captions"] = p.get("captions")
    if "videoVolume" not in e:   # montage.py sets this when shots carry natural sound - never override it
        e["videoVolume"] = p.get("videoVolume", 1)
    ep.write_text(json.dumps(e, indent=1), encoding="utf-8")
    print(f"[preset] applied '{a.name}' to {a.job}: {len(cuts)} cuts, {len(fx)} fx, {len(zooms)} push-ins, "
          f"duration {D:.2f}s (style target {p['target_duration']}s)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["save", "apply", "list"])
    ap.add_argument("--name")
    ap.add_argument("--ref")
    ap.add_argument("--job")
    a = ap.parse_args()
    if a.cmd == "save":
        save(a)
    elif a.cmd == "apply":
        apply(a)
    else:
        for d in sorted(STYLES.glob("*/preset.json")):
            p = json.loads(d.read_text(encoding="utf-8"))
            print(f"- {p['name']}: {p['target_duration']}s, {len(p.get('cut_times', []))} cuts, ref {p['ref_video']}")


if __name__ == "__main__":
    main()
