"""
MONTAGE builder - many clips -> one clean 1080x1920 cut, ready for Remotion effects.

  python montage.py raw/<job>/shots.json --job <job> [--sharpen-below 900] [--fps 30]

Per shot: trim -> (stabilise) -> speed / speed-ramp (+ optical-flow smoothing) -> per-clip colour LUT
          -> 9:16 crop around focus -> 1080x1920 @30 -> freeze.
Between shots: hard cut, or baked transition (dissolve / any ffmpeg xfade: slideleft, wipeleft, smoothleft,
          circleopen, radial, zoomin, hblur, fadeblack, fadewhite, ...).
Per-clip LUTs are picked up automatically from editor/public/jobs/<job>/luts/<clip-stem>.cube (colormatch.py --shots).
Writes cut.mp4, edit.json (duration, measured hard-cut times, dissolve times), cutlist.md.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import shots as S  # noqa: E402
import hdr  # noqa: E402

FF = "ffmpeg"
FP = "ffprobe"
JOBS = S.STUDIO / "editor" / "public" / "jobs"


def probe(p):
    j = json.loads(subprocess.run([FP, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(p)],
                                  capture_output=True, text=True).stdout)
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        rot = int(sd.get("rotation", rot))
    if abs(rot) in (90, 270):
        w, h = h, w
    n, d_ = (v.get("avg_frame_rate") or "30/1").split("/")
    return {"w": w, "h": h, "audio": any(s["codec_type"] == "audio" for s in j["streams"]),
            "dur": float(j["format"]["duration"]), "fps": float(n) / float(d_) if float(d_) else 30.0}


def ramp_expr(shot):
    """setpts expression (seconds) for a speed ramp: nested piecewise-linear time remap of T"""
    nodes = S.remap_nodes(shot)
    expr = f"{nodes[-1][1]:.5f}+(T-{nodes[-1][0]:.5f})*{1 / S.speed_at(shot, nodes[-1][0]):.5f}"
    for (t0, o0), (t1, o1) in reversed(list(zip(nodes, nodes[1:]))):
        k = (o1 - o0) / max(t1 - t0, 1e-6)
        expr = f"if(lt(T\\,{t1:.5f})\\,{o0:.5f}+(T-{t0:.5f})*{k:.5f}\\,{expr})"
    return expr


def atempo_chain(sp):
    out = []
    while sp < 0.5:
        out.append("atempo=0.5"); sp /= 0.5
    while sp > 2.0:
        out.append("atempo=2.0"); sp /= 2.0
    if abs(sp - 1) > 1e-3:
        out.append(f"atempo={sp:.5f}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("shots")
    ap.add_argument("--job", required=True)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--sharpen-below", type=int, default=900, help="sharpen clips whose short side is below this")
    a = ap.parse_args()

    d = S.load(a.shots)
    shots = d["shots"]
    job = JOBS / a.job
    (job / "stab").mkdir(parents=True, exist_ok=True)
    luts = job / "luts"

    clips = {}
    for s in shots:
        p = S.clip_path(d, s)
        if str(p) not in clips:
            clips[str(p)] = {"idx": len(clips), "path": p, **probe(p)}
    any_audio = any(float(s.get("audio", 0)) > 0 for s in shots)

    # ---- stabilisation pass 1 (motion analysis) for shots that ask for it
    for i, s in enumerate(shots):
        if s.get("stab"):
            c = clips[str(S.clip_path(d, s))]
            r = subprocess.run([FF, "-y", "-v", "error", "-ss", f"{s['in']:.3f}", "-t", f"{s['out'] - s['in']:.3f}",
                                "-i", str(c["path"]), "-vf", f"vidstabdetect=shakiness=7:accuracy=15:result=stab/s{i}.trf",
                                "-f", "null", "-"], capture_output=True, text=True, cwd=str(job))
            if r.returncode:
                raise SystemExit(f"stabilise detect failed on shot {i + 1}: {r.stderr[-800:]}")

    TW, TH = 1080, 1920
    lines, vlab, alab, inputs, notes = [], [], [], [], []
    for i, s in enumerate(shots):
        c = clips[str(S.clip_path(d, s))]
        k = i   # one input per shot, opened AT the shot (fast seek - never decodes a long clip from its start)
        span = max(s["out"] - s["in"], S.out_len(s) + float(s.get("freeze", 0))) + 0.25
        inputs += ["-ss", f"{s['in']:.4f}", "-t", f"{span:.4f}", "-i", str(c["path"])]
        f = [f"trim=start=0:end={s['out'] - s['in']:.4f}", "setpts=PTS-STARTPTS"]
        if hdr.is_hdr(str(c["path"])):
            f.append(hdr.vf(c["path"]).rstrip(","))   # iPhone HLG / HDR10 -> SDR before anything else
        if s.get("stab"):
            f.append(f"vidstabtransform=input=stab/s{i}.trf:smoothing=12:optzoom=1:interpol=bicubic")
        min_sp = 1.0
        if s.get("ramp"):
            f.append(f"setpts=({ramp_expr(s)})/TB")
            min_sp = min(p[1] for p in s["ramp"])
        elif abs(float(s.get("speed", 1)) - 1) > 1e-3:
            f.append(f"setpts=PTS/{float(s['speed']):.5f}")
            min_sp = float(s["speed"])
        # slow motion: use the camera's REAL frames when it filmed fast enough (iPhone 60/120/240 fps); invent frames
        # (optical flow - slow, can wobble around edges) only when it didn't
        real_fr = c["fps"] * min_sp >= a.fps * 0.95
        if min_sp < 0.7:
            notes.append(f"shot {i + 1}: {min_sp:g}x on {c['fps']:g} fps -> " + ("real frames" if real_fr else "optical flow (film at 60+ fps for clean slow motion)"))
        if s.get("smooth", min_sp < 0.7 and not real_fr):
            f.append(f"minterpolate=fps={a.fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1")
        lut = luts / f"{Path(s['clip']).stem}.cube"
        if lut.exists():
            f.append(f"lut3d=file=luts/{lut.name}:interp=tetrahedral")
        # 9:16 crop around the focus point, plus optional extra zoom
        W, H, z = c["w"], c["h"], float(s.get("zoom", 1.0))
        if W / H > TW / TH:
            ch = H / z; cw = ch * TW / TH
        else:
            cw = W / z; ch = cw * TH / TW
        cw, ch = int(cw) // 2 * 2, int(ch) // 2 * 2
        cx = int(min(max(0, s.get("cropX", 0.5) * W - cw / 2), W - cw))
        cy = int(min(max(0, s.get("cropY", 0.5) * H - ch / 2), H - ch))
        f.append(f"crop={cw}:{ch}:{cx}:{cy}")
        f.append(f"scale={TW}:{TH}:flags=lanczos")
        if min(cw, ch) < a.sharpen_below:
            f.append("unsharp=5:5:0.5:5:5:0.0")
        f += [f"fps={a.fps}", "setsar=1", "scale=out_color_matrix=bt709:out_range=tv", "format=yuv420p",
              "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv", f"settb=1/{a.fps}"]
        if float(s.get("freeze", 0)) > 0:
            f.append(f"tpad=stop_mode=clone:stop_duration={float(s['freeze']):.3f}")
        lines.append(f"[{k}:v]{','.join(f)}[v{i}];")
        vlab.append(f"v{i}")

        if any_audio:
            L = S.out_len(s) + float(s.get("freeze", 0))
            vol = float(s.get("audio", 0))
            if vol > 0 and c["audio"]:
                if s.get("ramp"):
                    # ambience can't follow a changing speed without warping: play it at 1x for the shot length
                    end = min(c["dur"] - s["in"], L)
                    af = [f"atrim=start=0:end={end:.4f}", "asetpts=PTS-STARTPTS"]
                else:
                    af = [f"atrim=start=0:end={s['out'] - s['in']:.4f}", "asetpts=PTS-STARTPTS"]
                    af += atempo_chain(float(s.get("speed", 1)))
                af += [f"volume={vol:.3f}", "aresample=48000", "aformat=channel_layouts=stereo",
                       "afade=t=in:d=0.04", f"apad=whole_dur={L:.4f}", f"atrim=0:{L:.4f}",
                       f"afade=t=out:st={max(0, L - 0.06):.4f}:d=0.06"]
                lines.append(f"[{k}:a]{','.join(af)}[a{i}];")
            else:
                lines.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{L:.4f}[a{i}];")
            alab.append(f"a{i}")

    # ---- join shots: hard cut (concat) or baked xfade
    rows = S.timeline(d)
    acc_v, acc_a, acc_len = vlab[0], (alab[0] if any_audio else None), rows[0]["len"]
    for i in range(1, len(shots)):
        kind, name, dur = S.transition(shots[i])
        nv, na = f"jv{i}", f"ja{i}"
        if kind == "cut":
            lines.append(f"[{acc_v}][{vlab[i]}]concat=n=2:v=1:a=0,settb=1/{a.fps}[{nv}];")
            if any_audio:
                lines.append(f"[{acc_a}][{alab[i]}]concat=n=2:v=0:a=1[{na}];")
            acc_len += rows[i]["len"]
        else:
            off = acc_len - dur
            lines.append(f"[{acc_v}][{vlab[i]}]xfade=transition={name}:duration={dur:.3f}:offset={off:.4f}[{nv}];")
            if any_audio:
                lines.append(f"[{acc_a}][{alab[i]}]acrossfade=d={dur:.3f}[{na}];")
            acc_len = off + rows[i]["len"]
        acc_v, acc_a = nv, na
    lines.append(f"[{acc_v}]null[vout]" + (f";[{acc_a}]anull[aout]" if any_audio else ""))
    (job / "_montage.txt").write_text("\n".join(lines), encoding="utf-8")

    cmd = [FF, "-y", "-v", "error"] + inputs
    cmd += ["-/filter_complex", "_montage.txt", "-map", "[vout]"]
    cmd += (["-map", "[aout]", "-c:a", "aac", "-b:a", "256k"] if any_audio else [])
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", "-preset", "medium", "-crf", "16", "-g", "1", "-bf", "0",
            "-movflags", "+faststart", "cut.mp4"]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(job))
    if r.returncode:
        raise SystemExit(r.stderr[-3000:])
    (job / "_montage.txt").unlink(missing_ok=True)

    real = float(subprocess.run([FP, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                 str(job / "cut.mp4")], capture_output=True, text=True).stdout)
    # measure hard cuts frame-accurately; xfade transitions are reported as dissolves (no Remotion fx on them)
    cuts, dissolves, drift = [], [], 0.0
    for i in range(1, len(shots)):
        kind, name, dur = S.transition(shots[i])
        t = rows[i]["start"]
        if kind == "xfade":
            dissolves.append({"t": round(t, 3), "dur": dur, "type": name})
            continue
        # frame rounding of every shot drifts the real cut away from the plan: carry the drift measured at the previous
        # cut forward, search +-0.25 s, and take the clear picture change CLOSEST to where the cut should be
        t = t + drift
        lo_f = max(0, int(round((t - 0.25) * a.fps)))
        raw = subprocess.run([FF, "-v", "error", "-ss", f"{max(0, lo_f / a.fps - 0.004):.3f}", "-t", "0.5", "-i",
                              str(job / "cut.mp4"), "-vf", "scale=96:170,format=gray", "-f", "rawvideo", "-"],
                             capture_output=True).stdout
        fr = np.frombuffer(raw[: len(raw) // (96 * 170) * 96 * 170], np.uint8).reshape(-1, 170, 96).astype(float)
        if len(fr) >= 2:
            dd = np.abs(np.diff(fr, axis=0)).mean((1, 2))
            strong = [k for k in range(len(dd)) if dd[k] > 3 * (np.median(dd) + 0.5)]
            if strong:   # clear picture change -> measured frame, else calculated
                k = min(strong, key=lambda k: abs((lo_f + k + 1) / a.fps - t))
                cuts.append(round((lo_f + k + 1) / a.fps, 3))
            else:
                cuts.append(round(round(t * a.fps) / a.fps, 3))
        else:
            cuts.append(round(t, 3))
        drift = cuts[-1] - (t - drift)

    ep = job / "edit.json"
    base = {"video": f"jobs/{a.job}/cut.mp4", "words": [], "captions": None, "zooms": [], "cards": [], "texts": [],
            "images": [], "sfx": [], "music": None, "grade": {}, "fx": []}
    plan = json.loads(ep.read_text(encoding="utf-8")) if ep.exists() else base
    plan.update({"duration": round(real, 3), "fps": a.fps, "cuts": cuts, "dissolves": dissolves,
                 "shots": [{"start": r_["start"], "end": r_["end"]} for r_ in rows],
                 "videoVolume": 1 if any_audio else 0, "video": f"jobs/{a.job}/cut.mp4"})
    ep.write_text(json.dumps(plan, indent=1), encoding="utf-8")

    L = [f"# Montage - {a.job}", "", f"**{real:.2f}s**, {len(shots)} shots from {len(clips)} clips", "",
         "| # | clip | source | speed | on screen | into shot | extras |", "|---|---|---|---|---|---|---|"]
    for s, r_ in zip(shots, rows):
        sp = "ramp " + "/".join(f"{p[1]:g}" for p in s["ramp"]) if s.get("ramp") else f"{s.get('speed', 1):g}x"
        ex = ", ".join(x for x in [
            "stab" if s.get("stab") else "", f"freeze {s['freeze']}s" if s.get("freeze") else "",
            f"audio {s['audio']}" if s.get("audio") else "", f"zoom {s['zoom']}" if s.get("zoom", 1) != 1 else "",
            "LUT" if (luts / f"{Path(s['clip']).stem}.cube").exists() else ""] if x)
        L.append(f"| {r_['i'] + 1} | {s['clip']} | {s['in']:.2f}-{s['out']:.2f} | {sp} | {r_['start']:.2f}-{r_['end']:.2f} | "
                 f"{s.get('transition', 'cut')} | {ex} |")
    L += ["", f"Hard cuts (measured): {', '.join(f'{c:.3f}' for c in cuts) or '-'}",
          f"Baked transitions: {', '.join('{} @{:.2f}'.format(x['type'], x['t']) for x in dissolves) or '-'}"]
    (job / "cutlist.md").write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L + [""] + notes))


if __name__ == "__main__":
    main()
