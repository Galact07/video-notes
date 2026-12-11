"""
SPLIT RENDER - the fast, sharp final render (used by render.py by default).

Old way: Remotion screenshots the whole picture 30x per second (~280 ms/frame, every frame JPEG-compressed).
New way:
  1. FFmpeg builds the FOOTAGE layer straight from cut.mp4: colour grade (exact port of the CSS grade), push-ins/punch-ins
     (exact port of Reel.tsx zoomAt, sub-pixel via the perspective filter), film grain.
  2. Remotion renders only an OVERLAY layer (transparent PNG: captions, texts, graphics, letterbox, vignette, flash) and
     the audio mix (WAV). Frames FFmpeg can't reproduce (cards, layouts, b-roll, zoom-blur/whip/focus fx) are drawn by
     Remotion in full ("fullFrames") - same footage file, same colour, so there is no seam.
  3. FFmpeg stacks overlay on footage (10-bit 4:4:4), adds grain, loudness-masters the WAV, and encodes ONCE:
     H.264 High, BT.709 limited range (tagged), x264 medium, CRF 17, AAC 256k 48 kHz.

  graded_video(plan, job)  -> (video path for Remotion, plan with CSS grade ops removed)   (also used by --check)
  render(plan, job, out_mp4, lufs, concurrency) -> dict with timings + loudness
"""
import json
import math
import re
import shutil
import subprocess
import time
from pathlib import Path

STUDIO = Path.home() / "Documents" / "Reel Studio"
EDITOR = STUDIO / "editor"
PUBLIC = EDITOR / "public"
FF = "ffmpeg"
FP = "ffprobe"
W, H = 1080, 1920
TAGS = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]


# ---------------------------------------------------------------- exact ports of Reel.tsx timing maths
def _bezier(x1, y1, x2, y2):
    def f(p):
        lo, hi = 0.0, 1.0
        for _ in range(60):   # solve x(u) = p by bisection (monotonic for these control points)
            u = (lo + hi) / 2
            x = 3 * (1 - u) ** 2 * u * x1 + 3 * (1 - u) * u ** 2 * x2 + u ** 3
            lo, hi = (u, hi) if x < p else (lo, u)
        u = (lo + hi) / 2
        return 3 * (1 - u) ** 2 * u * y1 + 3 * (1 - u) * u ** 2 * y2 + u ** 3
    return f


EASE = _bezier(0.33, 0, 0.15, 1)


def _interp(t, a, b, va, vb, ease=None, clamp_left=False, clamp_right=False):
    p = (t - a) / (b - a) if b != a else 1.0
    if clamp_left:
        p = max(p, 0.0)
    if clamp_right:
        p = min(p, 1.0)
    if ease and 0 <= p <= 1:
        p = ease(p)
    return va + (vb - va) * p


def zoom_at(zooms, t):
    s, x, y = 1.0, 0.5, 0.5
    for z in zooms:
        st, en = z["start"], z["end"]
        if t < st or t > en + 0.35:
            continue
        frm, ease = z.get("from", 1), z.get("ease", "snap")
        x, y = z.get("x", 0.5), z.get("y", 0.5)
        if t <= en:
            if ease == "snap":
                s = z["to"]
            elif ease == "linear":
                s = _interp(t, st, en, frm, z["to"])
            else:
                ind = min(0.35, (en - st) / 2)
                s = _interp(t, st, st + ind, frm, z["to"], EASE, clamp_right=True)
                if z.get("hold") is False:
                    s = _interp(t, st, en, frm, z["to"], EASE)
        elif ease == "smooth":
            s = _interp(t, en, en + 0.3, z["to"], 1, EASE, clamp_right=True)
    return s, x, y


def fx_active(fx, t):
    for f in fx:
        k = f["type"]
        if k == "zoomBlurOut":
            d = f.get("dur", 0.25)
            if f["t"] - d <= t < f["t"]:
                return True
        elif k in ("zoomBlurIn", "focusIn"):
            d = f.get("dur", 0.3 if k == "zoomBlurIn" else 0.8)
            if f["t"] <= t < f["t"] + d:
                return True
        elif k == "shake":
            if f["t"] <= t < f["t"] + f.get("dur", 0.35):
                return True
        elif k in ("whipOut", "whipIn"):
            d = f.get("dur", 0.16)
            if (k == "whipOut" and f["t"] - d <= t < f["t"]) or (k == "whipIn" and f["t"] <= t < f["t"] + d):
                return True
    return False


def full_frames(plan, fps, n):
    """frame ranges Remotion must draw completely (FFmpeg can't reproduce them exactly)"""
    if plan.get("fit", "cover") != "cover":
        return [[0, n - 1]]
    full = [False] * n
    for f in range(n):
        if fx_active(plan.get("fx", []), f / fps):
            full[f] = True
    for key in ("cards",):
        for c in plan.get(key, []):
            for f in range(max(0, math.floor(c["start"] * fps)), min(n, math.ceil(c["end"] * fps) + 1)):
                full[f] = True
    for key in ("layouts", "broll"):   # same frame maths as their <Sequence>
        for c in plan.get(key, []):
            a = round(c["start"] * fps)
            for f in range(max(0, a), min(n, a + max(1, round((c["end"] - c["start"]) * fps)))):
                full[f] = True
    out, f = [], 0
    while f < n:
        if full[f]:
            g = f
            while g + 1 < n and full[g + 1]:
                g += 1
            out.append([max(0, f - 1), min(n - 1, g + 1)])   # 1-frame margin: identical pixels either way
            f = g + 1
        else:
            f += 1
    merged = []
    for a, b in out:
        if merged and a <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


# ---------------------------------------------------------------- colour grade (exact port of the CSS grade)
def _grade_ops(g):
    return any(abs(g.get(k, 1) - 1) > 1e-6 for k in ("brightness", "contrast", "saturate")) or abs(g.get("warmth", 0)) > 1e-6


def grade_chain(g):
    """FFmpeg filters equal to CSS brightness() contrast() saturate() + the soft-light warmth layer (sRGB values)"""
    f = []
    b, c = g.get("brightness", 1), g.get("contrast", 1)
    if abs(b - 1) > 1e-6 or abs(c - 1) > 1e-6:
        e = f"clip(((val/255*{b})-0.5)*{c}+0.5\\,0\\,1)*255"
        f.append(f"lutrgb=r='{e}':g='{e}':b='{e}'")
    s = g.get("saturate", 1)
    if abs(s - 1) > 1e-6:
        m = [[0.213 + 0.787 * s, 0.715 - 0.715 * s, 0.072 - 0.072 * s],
             [0.213 - 0.213 * s, 0.715 + 0.285 * s, 0.072 - 0.072 * s],
             [0.213 - 0.213 * s, 0.715 - 0.715 * s, 0.072 + 0.928 * s]]
        f.append("colorchannelmixer=" + ":".join(f"{n}={v:.6f}" for n, v in zip(
            ["rr", "rg", "rb", "gr", "gg", "gb", "br", "bg", "bb"], sum(m, []))))
    w = g.get("warmth", 0)
    if abs(w) > 1e-6:
        col = (255, 138, 42) if w > 0 else (42, 127, 255)
        o = abs(w)
        ex = []
        for cs in col:
            cs /= 255
            B = "(val/255)"
            if cs <= 0.5:
                sl = f"({B}-(1-2*{cs:.5f})*{B}*(1-{B}))"
            else:
                D = f"if(lte({B}\\,0.25)\\,((16*{B}-12)*{B}+4)*{B}\\,sqrt({B}))"
                sl = f"({B}+(2*{cs:.5f}-1)*({D}-{B}))"
            ex.append(f"clip(((1-{o})*{B}+{o}*{sl})*255\\,0\\,255)")
        f.append(f"lutrgb=r='{ex[0]}':g='{ex[1]}':b='{ex[2]}'")
    return f


def graded_video(plan, job):
    """If the plan has CSS grade ops, bake them into graded.mp4 ONCE (FFmpeg) and give Remotion that file with the
    ops removed - so stills, Remotion fullFrames and the FFmpeg footage layer all show exactly the same colour."""
    g = dict(plan.get("grade") or {})
    if not _grade_ops(g):
        return plan["video"], plan
    src = PUBLIC / plan["video"]
    dst = src.with_name("graded.mp4")
    key = json.dumps({k: g.get(k) for k in ("brightness", "contrast", "saturate", "warmth")}, sort_keys=True) + \
        f"|{src.stat().st_mtime_ns}"
    stamp = dst.with_suffix(".key")
    if not (dst.exists() and stamp.exists() and stamp.read_text() == key):
        vf = ",".join(["scale=in_color_matrix=bt709:in_range=tv,format=rgb24"] + grade_chain(g) +
                      ["scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"])
        r = subprocess.run([FF, "-y", "-v", "error", "-i", str(src), "-vf", vf, "-c:v", "libx264", "-crf", "12",
                            "-preset", "fast", "-g", "1", "-bf", "0", "-pix_fmt", "yuv420p", *TAGS, "-c:a", "copy",
                            "-movflags", "+faststart", str(dst)], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f"grade bake failed: {r.stderr[-1500:]}")
        stamp.write_text(key)
    p2 = dict(plan)
    p2["grade"] = {k: v for k, v in g.items() if k in ("vignette", "grain")}
    p2["video"] = dst.relative_to(PUBLIC).as_posix()
    return p2["video"], p2


# ---------------------------------------------------------------- footage layer (zooms) as FFmpeg segments
def zoom_segments(plan, fps, n, full):
    """[(first_frame, last_frame, kind, s0, slope, x, y)] covering 0..n-1; kind 'id' (untouched) / 'z' (zoom)"""
    isfull = [False] * n
    for a, b in full:
        for f in range(a, b + 1):
            isfull[f] = True
    vals = []
    for f in range(n):
        s, x, y = (1.0, 0.5, 0.5) if isfull[f] else zoom_at(plan.get("zooms", []), f / fps)
        if abs(s - 1) < 1e-6:
            s, x, y = 1.0, 0.5, 0.5
        vals.append((s, x, y))
    segs, f = [], 0
    while f < n:
        s0, x0, y0 = vals[f]
        g, slope = f, 0.0
        if f + 1 < n and vals[f + 1][1:] == (x0, y0) and (s0 == 1.0) == (vals[f + 1][0] == 1.0):
            slope = vals[f + 1][0] - s0
            g = f + 1
            while g + 1 < n and vals[g + 1][1:] == (x0, y0) and abs(vals[g + 1][0] - vals[g][0] - slope) < 1e-7 \
                    and (vals[g + 1][0] == 1.0) == (s0 == 1.0):
                g += 1
        segs.append((f, g, "id" if s0 == 1.0 and slope == 0 else "z", s0, slope, x0, y0))
        f = g + 1
    return segs


def _persp(s0, slope, x, y):
    """perspective filter: the source rectangle that a CSS scale(s) around (x, y) shows; 'in' = frame index in segment"""
    S = f"({s0:.7f}+{slope:.9f}*in)" if abs(slope) > 0 else f"{s0:.7f}"
    L, T = f"({x:.6f}*W*(1-1/{S}))", f"({y:.6f}*H*(1-1/{S}))"
    R, B = f"({L}+W/{S})", f"({T}+H/{S})"
    return (f"perspective=x0='{L}':y0='{T}':x1='{R}':y1='{T}':x2='{L}':y2='{B}':x3='{R}':y3='{B}'"
            f":interpolation=linear:sense=source:eval=frame")


def frames_in(video):
    r = subprocess.run([FP, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                        "stream=nb_read_packets", "-of", "csv=p=0", str(video)], capture_output=True, text=True)
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        return 0


# ---------------------------------------------------------------- loudness
def _loud(src, target):
    r = subprocess.run([FF, "-hide_banner", "-i", str(src), "-af", f"loudnorm=I={target}:TP=-1.5:LRA=11:print_format=json",
                        "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return json.loads(re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S).group(0))


# ---------------------------------------------------------------- main entry
def render(plan, job, out_mp4, lufs=-14, concurrency=6, keep=False):
    fps = int(plan.get("fps", 30))
    n = max(1, round(plan["duration"] * fps))
    work = STUDIO / "edits" / job / "_split"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    times = {}

    video, rplan = graded_video(plan, job)
    full = full_frames(rplan, fps, n)
    rplan = dict(rplan, fullFrames=full, layer="overlay")
    props = work / "props.json"
    props.write_text(json.dumps(rplan), encoding="utf-8")

    # ---- footage graph (FFmpeg): grade-baked source -> zooms (sub-pixel perspective)
    src = PUBLIC / video
    have = frames_in(src)
    segs = zoom_segments(rplan, fps, n, full)
    L = [f"[0:v]settb=1/{fps},setpts=N,tpad=stop_mode=clone:stop={max(0, n - have) + 2}[src0]"]
    if len(segs) == 1:
        a, b, kind, s0, sl, x, y = segs[0]
        L.append(f"[src0]trim=start_frame=0:end_frame={n}" + (f",{_persp(s0, sl, x, y)}" if kind == "z" else "") + "[foot]")
    else:
        L.append(f"[src0]split={len(segs)}" + "".join(f"[s{i}]" for i in range(len(segs))))
        for i, (a, b, kind, s0, sl, x, y) in enumerate(segs):
            L.append(f"[s{i}]trim=start_frame={a}:end_frame={b + 1},setpts=PTS-STARTPTS"
                     + (f",{_persp(s0, sl, x, y)}" if kind == "z" else "") + f"[p{i}]")
        L.append("".join(f"[p{i}]" for i in range(len(segs))) + f"concat=n={len(segs)}:v=1:a=0[foot]")
    # (measured on this 4-core laptop: a parallel FFmpeg footage pass fights Chrome for the CPU and was slower than
    # doing the footage inside the single composite below)
    t0 = time.time()
    r = subprocess.run(["node", "tools/run.mjs", "layers", str(props), str(work), f"--concurrency={concurrency}"],
                       cwd=str(EDITOR), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise SystemExit(f"Remotion layers failed:" + chr(10) + f"{(r.stderr or r.stdout)[-3000:]}")
    times["remotion"] = round(time.time() - t0, 1)
    pngs = sorted((work / "ov").glob("*.png"))
    if len(pngs) != n:
        raise SystemExit(f"overlay has {len(pngs)} frames, expected {n}")
    digits = len(re.search(r"(\d+)\.png$", pngs[0].name).group(1))
    prefix = re.sub(r"\d+\.png$", "", pngs[0].name)

    # ---- base picture = footage layer, with the fullFrames ranges replaced by Remotion's whole-picture JPEGs
    inputs = ["-i", str(src), "-framerate", str(fps), "-start_number", "0", "-reinit_filter", "0",
              "-i", str(work / "ov" / f"{prefix}%0{digits}d.png")]
    pieces, cur, k_in = [], 0, 2
    C = list(L)   # footage graph (grade-baked source -> zooms) ending in [foot]
    for a_, b_ in full:
        jp = sorted((work / f"full_{a_}").glob("*.png"))
        if len(jp) != b_ - a_ + 1:
            raise SystemExit(f"full frames {a_}-{b_}: {len(jp)} images, expected {b_ - a_ + 1}")
        m_ = re.search(r"(\d+)\.(png)$", jp[0].name)
        pat = re.sub(r"\d+\.(png)$", "", jp[0].name) + f"%0{len(m_.group(1))}d.{m_.group(2)}"
        inputs += ["-framerate", str(fps), "-start_number", m_.group(1), "-reinit_filter", "0", "-i", str(work / f"full_{a_}" / pat)]
        if a_ > cur:
            pieces.append(("foot", cur, a_ - 1))
        pieces.append(("jpg", k_in, b_ - a_ + 1))
        k_in += 1
        cur = b_ + 1
    if cur < n:
        pieces.append(("foot", cur, n - 1))
    nf = sum(1 for p_ in pieces if p_[0] == "foot")
    C.append(f"[foot]settb=1/{fps},setpts=N" + (f",split={nf}" + "".join(f"[f{i}]" for i in range(nf)) if nf > 1
                                                 else "[f0]" if nf == 1 else ",nullsink"))
    labels, fi = [], 0
    for i, p_ in enumerate(pieces):
        if p_[0] == "foot":
            C.append(f"[f{fi}]trim=start_frame={p_[1]}:end_frame={p_[2] + 1},setpts=PTS-STARTPTS[c{i}]")
            fi += 1
        else:   # Remotion whole-picture PNG (sRGB) -> BT.709 limited, like the overlay
            C.append(f"[{p_[1]}:v]settb=1/{fps},setpts=N,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[c{i}]")
        labels.append(f"[c{i}]")
    C.append("".join(labels) + (f"concat=n={len(labels)}:v=1:a=0," if len(labels) > 1 else "null,")
             + f"settb=1/{fps},setpts=N[bg]")
    # ---- composite in 4:2:0 (measured colour error 3.0 = same as the cut itself; 4:4:4 10-bit was 2.6 but 3x slower)
    grain = float((rplan.get("grade") or {}).get("grain", 0) or 0)
    noise = f",noise=c0s={max(1, round(grain * 160))}:c0f=t+u" if grain > 0 else ""
    C += [f"[1:v]settb=1/{fps},setpts=N,scale=out_color_matrix=bt709:out_range=tv,format=yuva420p[ov]",
          f"[bg][ov]overlay=format=yuv420:eof_action=pass{noise},"
          f"setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv[vout]"]
    graph = work / "graph.txt"
    graph.write_text(";\n".join(C), encoding="utf-8")

    # ---- audio: two-pass loudness on the Remotion mix (TP -2 leaves room for AAC overshoot -> QC max -1.0)
    wav = work / "audio.wav"
    a_args = []
    if wav.exists() and wav.stat().st_size > 1000:
        m = _loud(wav, lufs)
        silent = not math.isfinite(float(m["input_i"])) or float(m["input_i"]) < -60
        af = "aresample=48000" if silent else (f"loudnorm=I={lufs}:TP=-2:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
              f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,"
              f"aresample=48000")
        a_args = ["-map", f"{k_in}:a", "-af", af, "-c:a", "aac", "-b:a", "256k", "-ar", "48000"]
        times["lufs_in"] = float(m["input_i"])

    t1 = time.time()
    # -reinit_filter 0 (PNG input): Chrome may write fully empty frames as RGB and the rest as RGBA - without it FFmpeg
    # rebuilds the filter graph at every switch and loses frames
    cmd = [FF, "-y", "-v", "error", *inputs]
    if a_args:
        cmd += ["-i", str(wav)]
    cmd += ["-/filter_complex", str(graph), "-map", "[vout]", *a_args, "-frames:v", str(n),
            "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-profile:v", "high", "-level:v", "4.2",
            "-pix_fmt", "yuv420p", *TAGS, "-maxrate", "30M", "-bufsize", "60M",
            "-movflags", "+faststart", str(out_mp4)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise SystemExit(f"FFmpeg composite failed:\n{r.stderr[-3000:]}")
    times["ffmpeg"] = round(time.time() - t1, 1)
    times["segments"] = len(segs)
    times["full_frames"] = sum(b - a + 1 for a, b in full)
    times["frames"] = n
    if not keep:
        shutil.rmtree(work, ignore_errors=True)
    return times
