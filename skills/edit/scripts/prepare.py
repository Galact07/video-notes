"""
/edit step 1 - turn raw footage into a clean, tight cut + caption-ready words.

Uses the /watch analysis of the raw clip (words.json + report.json).

  python prepare.py <raw video> --analysis <dir> --job <name>
        [--max-pause 0.25] [--pad-in 0.06] [--pad-out 0.12]
        [--keep-fillers] [--keep-retakes] [--drop "12.0-14.5,30-31"] [--keep-only "0-20,25-40"]
        [--crop-x 0.5] [--denoise 12] [--no-cut]

Outputs (Reel Studio/editor/public/jobs/<job>/):
  cut.mp4       1080x1920, 30 fps, cleaned voice, all cuts made
  words.json    word timings re-mapped to the NEW timeline
  edit.json     starting edit plan for Remotion (captions on, nothing else yet)
  cutlist.md    every cut and why (for the user and for review)
"""
import argparse
import sys
import json
import re
import subprocess
from pathlib import Path

STUDIO = Path.home() / "Documents" / "Reel Studio"
FFMPEG = "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg" if Path("/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg").exists() else "ffmpeg"  # needs drawtext
FFPROBE = "ffprobe"
JOBS = STUDIO / "editor" / "public" / "jobs"

HARD_FILLERS = {"um", "uh", "umm", "uhh", "erm", "hmm", "ah", "uhm", "mm"}


def probe(v):
    r = subprocess.run([FFPROBE, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(v)],
                       capture_output=True, text=True)
    j = json.loads(r.stdout)
    vs = next(s for s in j["streams"] if s["codec_type"] == "video")
    w, h = int(vs["width"]), int(vs["height"])
    for sd in vs.get("side_data_list", []) or []:
        if abs(int(sd.get("rotation", 0))) in (90, 270):
            w, h = h, w
    return float(j["format"]["duration"]), w, h, any(s["codec_type"] == "audio" for s in j["streams"])


def ranges(s, with_speed=False):
    """'1-2,3.5-4@0.7' -> [(1,2),(3.5,4)]  (or with speed: [(1,2,1.0),(3.5,4,0.7)])"""
    out = []
    for part in (s or "").split(","):
        if "-" in part:
            sp = 1.0
            if "@" in part:
                part, sp = part.split("@"); sp = float(sp)
            a, b = part.split("-")
            out.append((float(a), float(b), sp) if with_speed else (float(a), float(b)))
    return out


def fmt(t):
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:05.2f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--analysis", required=True)
    ap.add_argument("--job", required=True)
    ap.add_argument("--max-pause", type=float, default=0.25, help="longest natural pause kept between phrases")
    ap.add_argument("--pad-in", type=float, default=0.06)
    ap.add_argument("--pad-out", type=float, default=0.12)
    ap.add_argument("--keep-fillers", action="store_true")
    ap.add_argument("--keep-retakes", action="store_true")
    ap.add_argument("--drop", default="", help="extra ranges to remove, source seconds")
    ap.add_argument("--keep-only", default="", help="if set, only these source ranges are considered")
    ap.add_argument("--crop-x", type=float, default=0.5, help="horizontal focus 0..1 when cropping wide video to 9:16")
    ap.add_argument("--denoise", type=float, default=-1, help="noise reduction dB (-1 = auto from the measured noise floor, 0 = off)")
    ap.add_argument("--no-cut", action="store_true", help="keep the timeline as-is (music videos, b-roll)")
    ap.add_argument("--segments", default="", help="exact source ranges in output order, e.g. '0-1.92,3.2-5.41' (no-speech edits)")
    ap.add_argument("--mute", action="store_true", help="drop the clip's own audio (music-only reels)")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--sharpen", type=float, default=0, help="unsharp amount for low-res sources (0.4-0.8 typical)")
    ap.add_argument("--lut", default="", help=".cube colour LUT from colormatch.py (applied before scaling)")
    a = ap.parse_args()

    src = Path(a.video).resolve()
    an = Path(a.analysis)
    dur, W, H, has_audio = probe(src)
    has_audio = has_audio and not a.mute
    words = json.loads((an / "words.json").read_text(encoding="utf-8")) if (an / "words.json").exists() else []
    rep = json.loads((an / "report.json").read_text(encoding="utf-8")) if (an / "report.json").exists() else {}
    retakes = (rep.get("speech") or {}).get("possible_retakes", [])

    reasons = []  # (start, end, why)
    removed = set()
    norm = lambda w: re.sub(r"[^a-z0-9']", "", w.lower())
    if not a.keep_fillers:
        for i, w in enumerate(words):
            if norm(w["word"]) in HARD_FILLERS:
                removed.add(i); reasons.append((w["start"], w["end"], f"filler '{w['word']}'"))
    if not a.keep_retakes:
        for r in retakes:
            a0, b0 = r["first_take_start"], r["retake_start"]
            ids = [i for i, w in enumerate(words) if a0 - 1e-3 <= w["start"] < b0 - 1e-3]
            removed.update(ids)
            if ids:
                reasons.append((a0, words[ids[-1]]["end"], f"first take of a repeated line: \"{r.get('first_take_text', '')}\""))
    for x, y in ranges(a.drop):
        ids = [i for i, w in enumerate(words) if w["start"] < y and w["end"] > x]
        removed.update(ids); reasons.append((x, y, "dropped by request"))
    keep_only = ranges(a.keep_only)
    if keep_only:
        for i, w in enumerate(words):
            if not any(x <= w["start"] < y for x, y in keep_only):
                removed.add(i)

    kept = [w for i, w in enumerate(words) if i not in removed]

    # ---- build segments in source time
    speeds = {}
    if a.segments:
        segs = []
        for x, y, sp in ranges(a.segments, with_speed=True):
            segs.append((round(x, 3), round(y, 3)))
            speeds[len(segs) - 1] = sp
        kept = [w for w in kept if any(x <= w["start"] < y for x, y in segs)]
        reasons.append((0, 0, f"hand-picked segments: {a.segments}"))
    elif a.no_cut or not kept:
        segs = [(0.0, dur)]
    else:
        segs = []
        rem_sorted = sorted(words[i]["start"] for i in removed)
        for w in kept:
            s0 = max(0.0, w["start"] - a.pad_in)
            e0 = min(dur, w["end"] + a.pad_out)
            # never let padding reach into a removed word
            nxt_removed = [r for r in rem_sorted if r >= w["end"] - 1e-3]
            if nxt_removed:
                e0 = min(e0, nxt_removed[0] - 0.01)
            prv_removed = [words[i]["end"] for i in removed if words[i]["end"] <= w["start"] + 1e-3]
            if prv_removed:
                s0 = max(s0, max(prv_removed) + 0.01)
            if segs and s0 - segs[-1][1] <= a.max_pause and not any(segs[-1][1] < words[i]["start"] < s0 for i in removed):
                segs[-1] = (segs[-1][0], max(segs[-1][1], e0))
            else:
                segs.append((s0, e0))
        # natural breathing room: if a gap was removed, keep up to max-pause of it (split around the cut)
        segs = [(round(s, 3), round(e, 3)) for s, e in segs if e - s > 0.05]
        last = 0.0
        for s, e in segs:
            if s - last > 0.3:
                reasons.append((last, s, "dead air / pause"))
            last = e
        if dur - last > 0.3:
            reasons.append((last, dur, "dead air at end"))

    # ---- ffmpeg graph
    job = JOBS / a.job
    job.mkdir(parents=True, exist_ok=True)
    tw, th = 1080, 1920
    if W / H > tw / th + 0.01:   # wider than 9:16 -> crop width
        cw = int(round(H * tw / th / 2) * 2)
        cx = int(min(max(0, a.crop_x * W - cw / 2), W - cw))
        geo = f"crop={cw}:{H}:{cx}:0,scale={tw}:{th}:flags=lanczos"
    elif W / H < tw / th - 0.01:  # taller -> crop height
        ch = int(round(W * th / tw / 2) * 2)
        geo = f"crop={W}:{ch}:0:{(H - ch) // 2},scale={tw}:{th}:flags=lanczos"
    else:
        geo = f"scale={tw}:{th}:flags=lanczos"

    lines, vl, al = [], [], []
    for i, (s, e) in enumerate(segs):
        sp = speeds.get(i, 1.0)
        lines.append(f"[0:v]trim={s}:{e},setpts=(PTS-STARTPTS)/{sp}[v{i}];")
        vl.append(f"[v{i}]")
        if has_audio:
            d = e - s
            f = min(0.012, d / 4)
            tempo = f",atempo={sp}" if sp != 1.0 else ""
            d = d / sp
            lines.append(f"[0:a]atrim={s}:{e},asetpts=PTS-STARTPTS{tempo},afade=t=in:d={f},afade=t=out:st={d - f:.4f}:d={f}[a{i}];")
            al.append(f"[a{i}]")
    n = len(segs)
    if has_audio:
        lines.append("".join(x for p in zip(vl, al) for x in p) + f"concat=n={n}:v=1:a=1[vc][ac];")
        clean = "highpass=f=75,lowpass=f=16000"
        nr = a.denoise
        if nr < 0:   # auto: measure the room noise (quietest 10% of the clip) and only clean what is there
            floor = (rep.get("audio") or {}).get("noise_floor_db")
            nr = 0 if floor is None or floor < -58 else min(14, max(4, round((floor + 58) * 0.7 + 4)))
            reasons.append((0, 0, f"voice clean-up: noise floor {floor} dB -> noise reduction {nr} dB"))
        if nr > 0:
            clean += f",afftdn=nr={nr}:nf=-40:tn=1"
        clean += ",equalizer=f=200:t=q:w=1:g=-1.5,equalizer=f=3200:t=q:w=1.2:g=2,acompressor=threshold=-20dB:ratio=3:attack=5:release=90:makeup=2"
        lines.append(f"[ac]{clean},aresample=48000[aout];")
    else:
        lines.append("".join(vl) + f"concat=n={n}:v=1:a=0[vc];")
    sharp = f",unsharp=5:5:{a.sharpen}:5:5:0.0" if a.sharpen > 0 else ""
    lut = ""
    if a.lut:
        import shutil as _sh
        if Path(a.lut).resolve() != (job / "grade.cube").resolve():
            _sh.copyfile(a.lut, job / "grade.cube")
        lut = "lut3d=file=grade.cube:interp=tetrahedral,"   # relative path: ffmpeg runs inside the job folder
    sys.path.insert(0, str(Path(__file__).parent))
    import hdr
    tm = hdr.vf(src)   # iPhone HLG / HDR10 -> SDR first (else washed-out grey)
    lines.append(f"[vc]{tm}{lut}{geo}{sharp},fps={a.fps},setsar=1,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv[vout]")
    script = job / "_graph.txt"
    script.write_text("\n".join(lines), encoding="utf-8")
    cmd = [FFMPEG, "-y", "-v", "error", "-i", str(src), "-/filter_complex", str(script),
           "-map", "[vout]"] + (["-map", "[aout]", "-c:a", "aac", "-b:a", "256k"] if has_audio else []) + \
          ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", "-preset", "medium", "-crf", "16", "-g", "1", "-bf", "0", "-movflags", "+faststart",
           str(job / "cut.mp4")]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(job))
    if r.returncode:
        raise SystemExit(r.stderr[-3000:])
    script.unlink(missing_ok=True)

    # ---- remap words to the new timeline
    new_words, offset = [], 0.0
    for k, (s, e) in enumerate(segs):
        sp = speeds.get(k, 1.0)
        for w in kept:
            if s - 1e-3 <= w["start"] < e:
                new_words.append({"start": round(offset + (w["start"] - s) / sp, 3),
                                  "end": round(offset + (min(w["end"], e) - s) / sp, 3), "word": w["word"]})
        offset += (e - s) / sp
    # use the REAL length of the rendered cut (variable-frame-rate phone video can differ from the maths)
    real = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                           str(job / "cut.mp4")], capture_output=True, text=True).stdout.strip()
    new_dur = round(min(offset, float(real)) if real else offset, 3)
    (job / "words.json").write_text(json.dumps(new_words, indent=1), encoding="utf-8")

    # exact cut times in the OUTPUT (frame-accurate; phone VFR makes the maths drift by a frame or two)
    expected, acc = [], 0.0
    for k, (s0, e0) in enumerate(segs[:-1]):
        acc += (e0 - s0) / speeds.get(k, 1.0)
        expected.append(acc)
    cuts, drift = [], 0.0
    for t0_ in expected:
        t = t0_ + drift   # carry the drift measured at the previous cut (frame rounding / phone VFR)
        lo_f = max(0, int(round((t - 0.25) * a.fps)))
        lo = max(0.0, lo_f / a.fps - 0.004)   # land exactly on a frame boundary so frame k is at lo_f + k
        raw = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{lo:.3f}", "-t", "0.5", "-i", str(job / "cut.mp4"), "-vf",
                              "scale=96:170,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
        import numpy as _np
        fr = _np.frombuffer(raw[: len(raw) // (96 * 170) * 96 * 170], _np.uint8).reshape(-1, 170, 96).astype(float)
        if len(fr) >= 2:
            d = _np.abs(_np.diff(fr, axis=0)).mean((1, 2))
            # a jump cut inside one continuous shot can be nearly invisible: only trust the measurement when the
            # change clearly stands out, else keep the calculated time (exact on constant-frame-rate video)
            strong = [k for k in range(len(d)) if d[k] > 3 * (_np.median(d) + 0.5)]
            if strong:   # the clear change closest to where the cut should be
                k = min(strong, key=lambda k: abs((lo_f + k + 1) / a.fps - t))
                cuts.append(round((lo_f + k + 1) / a.fps, 3))
            else:
                cuts.append(round(round(t * a.fps) / a.fps, 3))
        else:
            cuts.append(round(t, 3))
        drift = cuts[-1] - t0_

    plan = {"duration": new_dur, "cuts": cuts, "fps": a.fps, "video": f"jobs/{a.job}/cut.mp4", "words": new_words,
            "captions": {}, "zooms": [], "cards": [], "texts": [], "images": [], "sfx": [], "music": None,
            "grade": {}}
    ep = job / "edit.json"
    if not ep.exists():
        ep.write_text(json.dumps(plan, indent=1), encoding="utf-8")
    else:  # keep creative decisions, refresh timing data
        old = json.loads(ep.read_text(encoding="utf-8"))
        old.update({"duration": new_dur, "words": new_words, "video": plan["video"], "cuts": cuts})
        ep.write_text(json.dumps(old, indent=1), encoding="utf-8")

    L = [f"# Cut list - {src.name}", "",
         f"- Source {dur:.2f}s -> cut **{new_dur:.2f}s** ({100 * (1 - new_dur / dur):.0f}% removed), {n} segments", "",
         "## Removed", ""]
    L += [f"- {fmt(x)} -> {fmt(y)} ({y - x:.2f}s): {why}" for x, y, why in sorted(reasons)] or ["- nothing"]
    L += ["", "## Kept segments (source time -> new time)", ""]
    off = 0.0
    for s, e in segs:
        L.append(f"- {fmt(s)}-{fmt(e)}  ->  {fmt(off)}-{fmt(off + e - s)}")
        off += e - s
    (job / "cutlist.md").write_text("\n".join(L), encoding="utf-8")
    print(f"[edit] cut {dur:.2f}s -> {new_dur:.2f}s in {n} segments -> {job / 'cut.mp4'}")
    if len(segs) > 1:
        print(f"[edit] cuts at (output time): {', '.join(f'{c:.3f}' for c in cuts)}")


if __name__ == "__main__":
    main()
