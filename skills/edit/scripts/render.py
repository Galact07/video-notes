"""
/edit step 3 - render the edit plan, master the audio, and produce review material.

  python render.py <job> [--preview] [--frames "1.2,3.4"] [--lufs -14]

- Renders editor/public/jobs/<job>/edit.json - default engine "split" (split.py: FFmpeg footage + Remotion overlay,
  3-5x faster, no JPEG step, BT.709); --engine remotion = old all-in-Remotion path (fallback)
- Masters audio: two-pass loudnorm to -14 LUFS, true peak -1.5 dBTP (Instagram/YouTube level)
- QC gate (qc.py) on the exported file: format, colour tags, length, loudness, black/frozen frames
- Writes Reel Studio/edits/<job>/<job>_vN.mp4 (never overwrites earlier versions)
- Writes review frames: edits/<job>/review_vN/ (a frame at every caption page, zoom, card, text, plus 1/sec sheet)
--preview renders at half resolution (fast check of timing; not for posting)
"""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

STUDIO = Path.home() / "Documents" / "Reel Studio"
EDITOR = STUDIO / "editor"
FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"
sys.path.insert(0, str(Path(__file__).parent))


def sh(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       shell=isinstance(cmd, str))
    if r.returncode:
        raise SystemExit(f"FAILED: {cmd}\n{(r.stderr or r.stdout)[-4000:]}")
    return r


def loudnorm(src, dst, target):
    r = subprocess.run([FFMPEG, "-hide_banner", "-i", str(src), "-vn", "-af",
                        f"loudnorm=I={target}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = json.loads(re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S).group(0))
    af = (f"loudnorm=I={target}:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
          f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,"
          f"aresample=48000")
    sh([FFMPEG, "-y", "-v", "error", "-i", str(src), "-c:v", "copy", "-af", af, "-c:a", "aac", "-b:a", "256k",
        "-shortest", "-movflags", "+faststart", str(dst)])
    r = subprocess.run([FFMPEG, "-hide_banner", "-i", str(dst), "-vn", "-af", "loudnorm=print_format=json",
                        "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = json.loads(re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S).group(0))
    return float(m["input_i"]), float(out["input_i"]), float(out["input_tp"])


def grid(shots, outdir):
    """12 images per grid (6x2), in time order -> keymoments_NN.jpg"""
    for k in range(0, len(shots), 12):
        lst = outdir / "_list.txt"
        lst.write_text("\n".join(f"file '{p.as_posix()}'" for p in shots[k:k + 12]), encoding="utf-8")
        sh([FFMPEG, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf",
            "scale=270:-2,tile=6x2:padding=4", "-frames:v", "1", "-update", "1",
            str(outdir / f"keymoments_{k // 12 + 1:02d}.jpg")])
        lst.unlink()


def auto_check_times(plan):
    """Moments most likely to hide mistakes: start, end, and around every transition."""
    out = [("start", 0.1), ("end", max(0, plan["duration"] - 0.1))]
    out += [("no-face-detected", round((x + y) / 2, 2)) for x, y in plan.get("faceGaps", [])]
    for f in plan.get("fx", []):
        if f["type"] == "zoomBlurIn":
            out += [("fx-in", f["t"] + 0.04), ("fx-settled", f["t"] + f.get("dur", 0.3) + 0.05)]
        elif f["type"] == "zoomBlurOut":
            out += [("fx-out", f["t"] - 0.08)]
        elif f["type"] == "focusIn":
            out += [("focus", f["t"] + f.get("dur", 0.8) * 0.5)]
    return out


def broll_faces(plan):
    """face tracks inside b-roll clips (cached next to the media file) so captions avoid those faces too"""
    from facemap import detect, smooth_track
    out = {}
    for b in plan.get("broll", []):
        mp = EDITOR / "public" / b["src"]
        cache = mp.with_suffix(".faces.json")
        if not cache.exists():
            tr = smooth_track(detect(mp, 3, mp.parent / "_faces_tmp"))
            cache.write_text(json.dumps(tr), encoding="utf-8")
        out[b["src"]] = json.loads(cache.read_text(encoding="utf-8"))
    return out


def write_review_pack(job, plan, cd, uniq, labels, warns):
    """Everything an independent reviewer needs - and nothing else (keeps its token cost small)."""
    words = plan.get("words") or []
    pages = [" ".join(w["word"] for w in words[i:j]) for i, j in plan.get("pages", [])]
    brief = STUDIO / "edits" / job / "brief" / "brief.md"
    L = [f"# Review pack - {job}", "",
         f"Rubric: {Path(__file__).parent.parent / 'review_rubric.md'}", "",
         f"- Length {plan['duration']:.2f}s, 1080x1920; captions: {'yes' if plan.get('captions') is not None and words else 'no'}; "
         f"layouts: {len(plan.get('layouts', []))}; graphics: {len(plan.get('graphics', []))}; b-roll: {len(plan.get('broll', []))}; "
         f"texts: {len(plan.get('texts', []))}; fx: {len(plan.get('fx', []))}; face map: {'yes' if plan.get('faceTrack') else 'no'}",
         f"- Edit brief: {brief if brief.exists() else '(none)'}",
         f"- Style notes: {plan.get('styleNotes', '(see brief)')}", "",
         "## Images to view (time order, 12 stills per grid, left->right, top->bottom)"]
    L += [f"- {g}" for g in sorted(cd.glob("keymoments_*.jpg"))]
    L += ["", "## What each still should show"] + [f"- {t:6.2f}s: {'; '.join(labels[t])}" for t in uniq]
    if pages:
        spans = [(words[i]["start"], words[j - 1]["end"]) for i, j in plan.get("pages", [])]
        L += ["", "## Planned caption lines (exact on-screen times; trailing commas are dropped ON PURPOSE by the caption style)"]
        L += [f"- {a_:5.2f}-{b_:5.2f}s  {p_}" for (a_, b_), p_ in zip(spans, pages)]
    L += ["", "Note: the time next to each still is the moment captured; a caption label at that time means 'this line should be visible'."]
    L += ["", "## Automatic safety warnings"] + ([f"- {w}" for w in warns] or ["- none"])
    (cd / "REVIEW_PACK.md").write_text("\n".join(L), encoding="utf-8")


def resolve_pages(plan):
    """Caption pages: Claude's hand-written phrase breaks ("pageText") if present, else automatic.
    pageText = ["TODAY I AM", "GOING TO SHOW YOU", ...] - must cover every word, in order."""
    from pages import build_pages
    words = plan.get("words") or []
    st = plan.get("captions") or {}
    pt = plan.get("pageText")
    if pt:
        out, i = [], 0
        for line in pt:
            n = len(line.split())
            got = " ".join(re.sub(r"[^\w']", "", w["word"]).lower() for w in words[i:i + n])
            want = " ".join(re.sub(r"[^\w']", "", x).lower() for x in line.split())
            if got != want:
                raise SystemExit(f"pageText mismatch at word {i}: expected '{got}' but pageText says '{want}'")
            out.append([i, i + n]); i += n
        if i != len(words):
            raise SystemExit(f"pageText covers {i} of {len(words)} words")
        return out
    return [list(p) for p in build_pages(words, st.get("maxWords", 3), st.get("maxChars", 18))]


def review_times(plan):
    words = plan.get("words") or []
    pages = [words[i:j] for i, j in plan.get("pages", [])]
    ts =[("caption", round((p[0]["start"] + p[-1]["end"]) / 2, 2), " ".join(x["word"] for x in p)) for p in pages]
    for z in plan.get("zooms", []):
        ts.append(("zoom", round(min(z["end"], z["start"] + 0.4), 2), f"zoom to {z['to']}"))
    for c in plan.get("cards", []):
        ts.append(("card", round(c["start"] + (c.get("inDur", 0.4)) + 0.1, 2), "card"))
    for t in plan.get("texts", []):
        ts.append(("text", round(t["start"] + 0.35, 2), t["text"]))
    for im in plan.get("images", []):
        ts.append(("image", round(im["start"] + 0.35, 2), im["src"]))
    for l in plan.get("layouts", []):
        ts.append(("layout", round(l["start"] + 0.4, 2), f"{l['type']} {Path(l.get('src', '')).name}"))
        for z in l.get("zooms", []):
            ts.append(("screen-zoom", round(z["t"] + z.get("dur", 0.5) + 0.05, 2), f"zoom {z['scale']} at {z['x']},{z['y']}"))
    for g in plan.get("graphics", []):
        if g["type"] == "list":
            for k_, rt in enumerate(g.get("reveal") or [g["start"] + 0.35 * k for k in range(len(g.get("items", [])))]):
                ts.append(("list", round(rt + 0.3, 2), f"item {k_ + 1}: {g['items'][k_]}"))
        elif g["type"] != "progress":
            ts.append((g["type"], round(g["start"] + 0.45, 2), g.get("title", "") or str(g.get("to", ""))))
    for b in plan.get("broll", []):
        ts.append(("broll", round(b["start"] + 0.2, 2), Path(b["src"]).name))
    return sorted(ts, key=lambda x: x[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--check", action="store_true", help="NO video: render key moments as stills (~3 s each) for review")
    ap.add_argument("--lufs", type=float, default=-14)
    ap.add_argument("--frames", default="", help="extra review timestamps, comma separated")
    ap.add_argument("--concurrency", default="", help="parallel render threads (default: 6, or 4 with layouts/b-roll)")
    ap.add_argument("--engine", choices=["auto", "split", "remotion"], default="auto",
                    help="auto = split, or remotion when > 35%% of frames are layouts/b-roll/cards")
    a = ap.parse_args()

    jobdir = EDITOR / "public" / "jobs" / a.job
    props = jobdir / "edit.json"
    plan = json.loads(props.read_text(encoding="utf-8"))
    plan["pages"] = resolve_pages(plan)
    from media import localize
    plan, notes = localize(plan, a.job)
    for n_ in notes:
        print(f"[edit] media: {n_}")
    plan["brollFaces"] = broll_faces(plan)
    from safety import place
    plan, warns = place(plan)
    props.write_text(json.dumps(plan, indent=1), encoding="utf-8")
    for w in warns:
        print(f"[edit] SAFETY: {w}")
    outdir = STUDIO / "edits" / a.job
    outdir.mkdir(parents=True, exist_ok=True)
    n = 1 + max([int(m.group(1)) for p in outdir.glob(f"{a.job}_v*.mp4")
                 if (m := re.search(r"_v(\d+)", p.stem))] or [0])
    tag = f"v{n}" + ("_preview" if a.preview else "")
    raw = outdir / f"_render_{tag}.mp4"

    if not a.concurrency:
        a.concurrency = "4" if (plan.get("layouts") or plan.get("broll")) else "6"
    from split import graded_video
    _, vplan = graded_video(plan, a.job)     # same colour as the final (CSS grade baked by FFmpeg)
    vprops = props
    if vplan is not plan:
        vprops = jobdir / "_graded_plan.json"
        vprops.write_text(json.dumps(vplan), encoding="utf-8")

    if a.check:
        ts = review_times(plan) + [("extra", float(x), "") for x in a.frames.split(",") if x.strip()]
        ts += [(k, round(x, 2), "") for k, x in auto_check_times(plan)]
        uniq = []
        for t in sorted({round(t, 2) for _, t, _ in ts}):   # merge moments < 0.1 s apart (same picture)
            if not uniq or t - uniq[-1] >= 0.1:
                uniq.append(t)
        snap = lambda t: min(uniq, key=lambda u: abs(u - t))
        ts = [(k, snap(t), lab) for k, t, lab in ts]
        cd = outdir / f"check_{1 + len(list(outdir.glob('check_*')))}"
        print(f"[edit] rendering {len(uniq)} key-moment stills ...", flush=True)
        sh(["node", "tools/run.mjs", "stills", str(vprops), str(cd), ",".join(f"{t:.2f}" for t in uniq)], cwd=str(EDITOR))
        grid(sorted(cd.glob("0*.jpg")), cd)
        labels = {}
        for kind, t, lab in ts:
            labels.setdefault(round(t, 2), []).append(f"{kind} {lab}".strip())
        (cd / "index.md").write_text("\n".join(f"- {t:6.2f}s: {'; '.join(labels[t])}" for t in uniq), encoding="utf-8")
        write_review_pack(a.job, plan, cd, uniq, labels, warns)
        print(f"[edit] CHECK -> {cd} (grids: keymoments_*.jpg in time order, labels: index.md)")
        print(f"[edit] REVIEW PACK -> {cd / 'REVIEW_PACK.md'} (give this to the independent reviewer agent)")
        return

    t0 = time.time()
    final = outdir / f"{a.job}_{tag}.mp4"
    if a.engine == "auto" and not a.preview:
        a.engine = "split"
        from split import full_frames
        n_ = max(1, round(plan["duration"] * plan.get("fps", 30)))
        share = sum(b_ - a_ + 1 for a_, b_ in full_frames(vplan, plan.get("fps", 30), n_)) / n_
        if share > 0.35:   # mostly layouts/b-roll/cards: Remotion draws those frames whole anyway - one pass is faster
            a.engine = "remotion"
            print(f"[edit] {share:.0%} of frames are layouts/b-roll/cards -> remotion engine (faster for this reel)", flush=True)
    if a.engine == "split" and not a.preview:
        print(f"[edit] rendering {tag} (split engine) ...", flush=True)
        from split import render as split_render
        tm = split_render(plan, a.job, final, a.lufs, int(a.concurrency))
        print(f"[edit] rendered in {time.time() - t0:.0f}s (Remotion overlay+audio {tm['remotion']}s, FFmpeg {tm['ffmpeg']}s; "
              f"{tm['full_frames']}/{tm['frames']} frames drawn fully by Remotion)", flush=True)
    else:
        print(f"[edit] rendering {tag} (remotion engine) ...", flush=True)
        sh(["node", "tools/run.mjs", "render", str(vprops), str(raw), f"--concurrency={a.concurrency}"]
           + (["--scale=0.5"] if a.preview else []), cwd=str(EDITOR))
        print(f"[edit] rendered in {time.time() - t0:.0f}s", flush=True)
        before, after, tp = loudnorm(raw, final, a.lufs)
        raw.unlink(missing_ok=True)
        print(f"[edit] loudness {before:.1f} -> {after:.1f} LUFS, true peak {tp:.1f} dBTP", flush=True)
    if not a.preview:
        from qc import check
        ok, qlines = check(final, plan["duration"], a.lufs)
        for l_ in qlines:
            if not l_.strip().startswith("ok"):
                print(f"[edit] {l_}", flush=True)

    rv = outdir / f"review_{tag}"
    rv.mkdir(exist_ok=True)
    for p in rv.glob("*.jpg"):
        p.unlink()
    ts = review_times(plan) + [("extra", float(x), "") for x in a.frames.split(",") if x.strip()]
    lines = []
    for kind, t, label in ts:
        f = rv / f"{t:07.2f}_{kind}.jpg"
        sh([FFMPEG, "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", str(final), "-frames:v", "1", "-vf", "scale=540:-2",
            "-q:v", "3", str(f)])
        lines.append(f"- {t:6.2f}s [{kind}] {label}")
    sh([FFMPEG, "-y", "-v", "error", "-i", str(final), "-vf", "fps=1,scale=216:-2,tile=5x4:padding=4", "-q:v", "3",
        str(rv / "sheet_%02d.jpg")])
    (rv / "index.md").write_text("\n".join(lines), encoding="utf-8")
    grid(sorted(rv.glob("0*.jpg")), rv)
    print(f"[edit] DONE -> {final}")
    print(f"[edit] review frames -> {rv} ({len(ts)} key moments)")


if __name__ == "__main__":
    main()
