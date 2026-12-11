"""
REEL - the standard /edit process as 5 commands. Each prints a short summary (<= ~30 lines) and saves the job state in
raw/<job>/job.json, so any new chat continues with `python reel.py status <job>`.

  python reel.py new <job> --type montage|talking --ref <reference video | references/<name>> --clips <folder | video>
                    [--genre gym|travel|food|trek|talking] [--ref-speech] [--music own|reference|none]
      -> reference style read (/watch --quick + STYLE_CARD) and footage analysis, IN PARALLEL
  python reel.py brief <job> [--hits "1.2,2.4"] [--target 12]      montage: brief.jpg from raw/<job>/shots.json
  python reel.py build <job> [--strength 0.85] [--prepare "--max-pause 0.25 --drop 3-4"]
      -> colour match + cut (+ face map for talking). Then Claude writes the creative plan into edit.json.
  python reel.py check <job> [--frames "1.2,3.4"]                  stills + hook check + reviewer advice
  python reel.py final <job> [--cover 0.6]                          split render + QC gate + deliverables
  python reel.py status <job>
"""
import argparse
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
STUDIO = Path.home() / "Documents" / "Reel Studio"
PUBLIC = STUDIO / "editor" / "public"
WATCH = Path.home() / ".claude" / "skills" / "watch" / "scripts" / "analyze.py"
FF = "ffmpeg"
PY = sys.executable
VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}


def jpath(job):
    return STUDIO / "raw" / job / "job.json"


def load(job):
    p = jpath(job)
    if not p.exists():
        raise SystemExit(f"no job '{job}' - start with: python reel.py new {job} ...")
    return json.loads(p.read_text(encoding="utf-8"))


def save(st):
    st["updated"] = time.strftime("%Y-%m-%d %H:%M")
    jpath(st["job"]).write_text(json.dumps(st, indent=1), encoding="utf-8")


def run(cmd, cwd=None, quiet=False):
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise SystemExit(f"FAILED: {' '.join(str(c) for c in cmd[:4])} ...\n{(r.stderr or r.stdout)[-2500:]}")
    return r.stdout


def tail(text, n):
    lines = [l for l in text.splitlines() if l.strip()]
    return "\n".join(lines[-n:])


# ---------------------------------------------------------------- new
def cmd_new(a):
    raw = STUDIO / "raw" / a.job
    raw.mkdir(parents=True, exist_ok=True)
    ref = Path(a.ref)
    ref = ref if ref.is_absolute() else STUDIO / ref
    if ref.is_dir():
        refdir = ref
        ref_video = next((p for p in sorted(ref.iterdir()) if p.suffix.lower() in VIDEO), None)
    else:
        refdir = STUDIO / "references" / ref.stem.replace(" ", "_")[:40]
        ref_video = ref
    if not ref_video or not ref_video.exists():
        raise SystemExit(f"reference video not found: {a.ref}")
    clips = Path(a.clips)
    clips = clips if clips.is_absolute() else STUDIO / clips
    if not clips.exists():
        raise SystemExit(f"footage not found: {a.clips}")
    st = {"job": a.job, "type": a.type, "genre": a.genre or ("talking" if a.type == "talking" else ""),
          "ref_video": str(ref_video), "ref_dir": str(refdir / "analysis"), "footage": str(clips),
          "music": a.music, "created": time.strftime("%Y-%m-%d %H:%M"), "stage": "new", "checks": 0, "finals": []}

    t0 = time.time()
    ra = refdir / "analysis"
    procs = []
    if not (ra / "report.json").exists() or (ra / "report.json").stat().st_mtime < ref_video.stat().st_mtime:
        procs.append(("reference", subprocess.Popen(
            [PY, WATCH, ref_video, "--out", ra, "--mode", "reference", "--quick"] + (["--speech"] if a.ref_speech else []),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")))
    if a.type == "montage":
        folder = clips if clips.is_dir() else clips.parent
        procs.append(("footage", subprocess.Popen([PY, HERE / "ingest.py", folder], stdout=subprocess.PIPE,
                                                  stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")))
        st["footage_report"] = str(folder.parent / "clips.md")
    else:
        src = clips if clips.is_file() else next(p for p in sorted(clips.iterdir()) if p.suffix.lower() in VIDEO)
        st["source"] = str(src)
        procs.append(("footage", subprocess.Popen([PY, WATCH, src, "--out", raw / "analysis", "--mode", "raw"],
                                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                                  encoding="utf-8", errors="replace")))
        st["footage_report"] = str(raw / "analysis" / "report.md")
    outs = {}
    for name, p in procs:
        out, _ = p.communicate()
        if p.returncode:
            raise SystemExit(f"{name} analysis failed:\n{out[-2000:]}")
        outs[name] = out
    from style_card import build
    card, lines = build(ra, ref_video)
    save(st)

    print(f"[reel] {a.job}: analysed in {time.time() - t0:.0f}s (reference + footage in parallel)")
    print("\n".join(lines[:12]))
    print(f"\n[reel] footage: {st['footage_report']}")
    rep = Path(st["footage_report"])
    if rep.exists():
        L = rep.read_text(encoding="utf-8").splitlines()
        print("\n".join(L[:16] if a.type == "montage" else [l for l in L[:12] if l.startswith("- ")]))
    print("\n[reel] NEXT: look at STYLE_LOOK.jpg + STYLE_TRANSITIONS.jpg + the footage sheet(s), fill the Decisions in "
          f"{ra / 'STYLE_CARD.md'}, then " + ("write raw/<job>/shots.json and run `reel.py brief`" if a.type == "montage"
                                               else "run `reel.py build` (cuts dead air/fillers/retakes)"))


# ---------------------------------------------------------------- brief
def cmd_brief(a):
    st = load(a.job)
    if st["type"] != "montage":
        raise SystemExit("talking reels: the brief is the caption plan - run `reel.py build`")
    shots = STUDIO / "raw" / a.job / "shots.json"
    card = json.loads((Path(st["ref_dir"]) / "STYLE_CARD.json").read_text(encoding="utf-8"))
    hits = a.hits or ",".join(f"{t:.3f}" for t in card["cut_times"])
    out = run([PY, HERE / "brief.py", "--shots", shots, "--job", a.job, "--hits", hits,
               "--target", str(a.target or card["duration"])])
    st["stage"] = "brief"
    save(st)
    print(tail(out, 25))
    print(f"\n[reel] NEXT: show the user edits/{a.job}/brief/brief.jpg + 5-line summary -> approval (or 'go'), then `reel.py build`")


# ---------------------------------------------------------------- build
def cmd_build(a):
    st = load(a.job)
    job = PUBLIC / "jobs" / a.job
    t0 = time.time()
    if st["type"] == "montage":
        shots = STUDIO / "raw" / a.job / "shots.json"
        o1 = run([PY, HERE / "colormatch.py", "--ref", st["ref_video"], "--shots", shots, "--outdir", job / "luts",
                  "--strength", a.strength])
        o2 = run([PY, HERE / "montage.py", shots, "--job", a.job])
        print(tail(o1, 12) + "\n" + tail(o2, 14))
    else:
        job.mkdir(parents=True, exist_ok=True)
        o1 = run([PY, HERE / "colormatch.py", "--ref", st["ref_video"], "--src", st["source"], "--out", job / "match.cube",
                  "--strength", a.strength, "--preview", STUDIO / "edits" / a.job / "match_preview.jpg"])
        (STUDIO / "edits" / a.job).mkdir(parents=True, exist_ok=True)
        extra = shlex.split(a.prepare or "")
        o2 = run([PY, HERE / "prepare.py", st["source"], "--analysis", STUDIO / "raw" / a.job / "analysis", "--job", a.job,
                  "--lut", job / "match.cube"] + extra)
        o3 = run([PY, HERE / "facemap.py", a.job])
        print(tail(o1, 5) + "\n" + tail(o2, 4) + "\n" + tail(o3, 3))
        print(f"[reel] cut list: {job / 'cutlist.md'}   colour preview: edits/{a.job}/match_preview.jpg")
    st["stage"] = "build"
    save(st)
    print(f"[reel] built in {time.time() - t0:.0f}s -> {job / 'edit.json'}")
    print("[reel] NEXT: write the creative plan into edit.json (captions/pageText, zooms, fx, texts, music, sfx, grade)"
          " following STYLE_CARD decisions + genres.md, then `reel.py check`")


# ---------------------------------------------------------------- check
def hook_report(plan):
    ev = []
    ev += [("cut", c) for c in plan.get("cuts", [])]
    ev += [("zoom", z["start"]) for z in plan.get("zooms", [])]
    ev += [("text", t["start"]) for t in plan.get("texts", [])]
    ev += [("fx", f["t"]) for f in plan.get("fx", [])]
    ev += [("graphic", g["start"]) for g in plan.get("graphics", [])]
    words = plan.get("words") or []
    if words and plan.get("captions") is not None:
        ev.append(("caption", words[0]["start"]))
    ev = sorted((t, k) for k, t in ev if t is not None and t > 0.02)
    first = ev[0] if ev else (None, None)
    if first[0] is None:
        return "HOOK WARN: nothing changes on screen at all - add a cut, punch-in or text in the first second"
    if first[0] > 1.5:
        return f"HOOK WARN: first change at {first[0]:.2f}s ({first[1]}) - open on the strongest moment / add a hook text by ~1 s"
    return f"hook ok: first change at {first[0]:.2f}s ({first[1]})"


def cmd_check(a):
    st = load(a.job)
    out = run([PY, HERE / "render.py", a.job, "--check"] + (["--frames", a.frames] if a.frames else []))
    plan = json.loads((PUBLIC / "jobs" / a.job / "edit.json").read_text(encoding="utf-8"))
    print("\n".join(l for l in out.splitlines() if "SAFETY" in l or "CHECK" in l or "REVIEW" in l or "media:" in l))
    print("[reel] " + hook_report(plan))
    heavy = st["type"] == "talking" and (plan.get("layouts") or plan.get("graphics") or plan.get("broll"))
    st["checks"] = st.get("checks", 0) + 1
    st["stage"] = "check"
    save(st)
    print("[reel] independent reviewer: " + ("REQUIRED once on the near-final check (talking reel with layouts/graphics/b-roll)"
                                             if heavy else "skip unless a self-score is < 9 (automatic checks cover this reel type)"))
    print("[reel] NEXT: look at the keymoments grids, fix edit.json, re-check; when every score >= 9: `reel.py final`")


# ---------------------------------------------------------------- final
def cmd_final(a):
    st = load(a.job)
    out = run([PY, HERE / "render.py", a.job])
    print("\n".join(l for l in out.splitlines() if l.startswith("[edit] rendered") or "QC" in l or "FAIL" in l or "WARN" in l))
    edits = STUDIO / "edits" / a.job
    final = max(edits.glob(f"{a.job}_v*.mp4"), key=lambda p: p.stat().st_mtime)
    qc = final.with_suffix(".qc.md").read_text(encoding="utf-8")
    deliver = [final]
    if st.get("music") == "reference":
        nm = final.with_name(final.stem + "_NO_MUSIC_post_with_Use_audio.mp4")
        plan = json.loads((PUBLIC / "jobs" / a.job / "edit.json").read_text(encoding="utf-8"))
        if (plan.get("videoVolume", 1) or 0) > 0:
            # same picture, sound without the borrowed music: re-mix ONLY the audio (seconds), copy the video
            p2 = dict(plan, music=None)
            tmp = PUBLIC / "jobs" / a.job / "_nomusic.json"
            wav = edits / "_nomusic.wav"
            tmp.write_text(json.dumps(p2), encoding="utf-8")
            run(["node", "tools/run.mjs", "audio", tmp, wav], cwd=str(STUDIO / "editor"))
            from split import _loud
            m = _loud(wav, -14)
            af = (f"loudnorm=I=-14:TP=-2:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
                  f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,aresample=48000")
            run([FF, "-y", "-v", "error", "-i", final, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", af,
                 "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-shortest", "-movflags", "+faststart", nm])
            tmp.unlink(missing_ok=True)
            wav.unlink(missing_ok=True)
        else:
            run([FF, "-y", "-v", "error", "-i", final, "-c:v", "copy", "-an", nm])
        deliver.append(nm)
    cover = final.with_name(final.stem + "_cover.jpg")
    run([FF, "-y", "-v", "error", "-ss", str(a.cover), "-i", final, "-frames:v", "1", "-q:v", "2", cover])
    deliver.append(cover)
    L = [f"# Delivery - {a.job}", "", *[f"- {p.name}" for p in deliver], "", "## QC", qc, "",
         "## Posting checklist",
         "- Instagram app: Settings -> Data usage and media quality -> 'Upload at highest quality' ON",
         "- Use the cover image as the reel cover (Edit cover -> Add from camera roll)"]
    if st.get("music") == "reference":
        L.append("- Post the NO_MUSIC file and add the reference's sound with Instagram 'Use audio' (licensed by Instagram)")
    (edits / "DELIVERY.md").write_text("\n".join(L), encoding="utf-8")
    st["finals"] = st.get("finals", []) + [final.name]
    st["stage"] = "final"
    save(st)
    print(f"[reel] DELIVERY -> {edits / 'DELIVERY.md'}  ({len(deliver)} files)")


def cmd_status(a):
    st = load(a.job)
    nxt = {"new": "write the plan (montage: shots.json -> `brief`; talking: `build`)", "brief": "user approval -> `build`",
           "build": "creative plan in edit.json -> `check`", "check": "fix -> `check` again, or `final`",
           "final": "done - deliver, or change edit.json -> `check` -> `final`"}[st["stage"]]
    print(json.dumps({k: st[k] for k in ("job", "type", "genre", "stage", "checks", "finals", "updated") if k in st}, indent=1))
    print(f"[reel] style card: {Path(st['ref_dir']) / 'STYLE_CARD.md'}\n[reel] NEXT: {nxt}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("new"); p.add_argument("job"); p.add_argument("--type", choices=["montage", "talking"], required=True)
    p.add_argument("--ref", required=True); p.add_argument("--clips", required=True); p.add_argument("--genre", default="")
    p.add_argument("--ref-speech", action="store_true"); p.add_argument("--music", choices=["own", "reference", "none"], default="reference")
    p = sub.add_parser("brief"); p.add_argument("job"); p.add_argument("--hits", default=""); p.add_argument("--target", type=float)
    p = sub.add_parser("build"); p.add_argument("job"); p.add_argument("--strength", default="0.85"); p.add_argument("--prepare", default="")
    p = sub.add_parser("check"); p.add_argument("job"); p.add_argument("--frames", default="")
    p = sub.add_parser("final"); p.add_argument("job"); p.add_argument("--cover", type=float, default=0.5)
    p = sub.add_parser("status"); p.add_argument("job")
    a = ap.parse_args()
    {"new": cmd_new, "brief": cmd_brief, "build": cmd_build, "check": cmd_check, "final": cmd_final, "status": cmd_status}[a.cmd](a)
