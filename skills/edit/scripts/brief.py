"""
EDIT BRIEF - the "paper edit". Decide every shot BEFORE cutting/rendering; the user approves this.

  python brief.py <raw video> --segments "0-1.92,3.2-5.41,19.6-21.85@0.65" --job <name>
        [--hits "1.92,4.13,7.31"] [--target 11.1]

Writes edits/<job>/brief/:
  brief.jpg  one row per shot: IN frame | MIDDLE | OUT frame (+ 0.3 s AFTER the out point, to see what we cut away from)
  brief.md   shot table: source range, speed, output timing, length, nearest music hit, automatic warnings
Warnings: soft/blurry in or out frame, subject moving fast at a cut point, very short shots, total length vs target.
"""
import argparse
import subprocess
from pathlib import Path

import numpy as np

STUDIO = Path.home() / "Documents" / "Reel Studio"
FFMPEG = "ffmpeg"
TW, TH = 216, 384


def grab(v, t, w=TW, h=TH):
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    import hdr
    raw = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{max(0, t):.3f}", "-i", str(v), "-frames:v", "1", "-vf",
                          f"{hdr.vf(v)}scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    if len(raw) < w * h * 3:
        return np.zeros((h, w, 3), np.uint8)
    return np.frombuffer(raw[:w * h * 3], np.uint8).reshape(h, w, 3).copy()


def sharp(img):
    g = img.astype(np.float32) @ np.array([0.299, 0.587, 0.114])
    return float((-4 * g[1:-1, 1:-1] + g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]).var())


def motion(v, t):
    a, b = grab(v, t - 0.1, 96, 170).astype(np.float32), grab(v, t + 0.1, 96, 170).astype(np.float32)
    return float(np.abs(a - b).mean())


_AN = None


def label(img, text):
    """reuse the tiny bitmap font from the /watch engine (loaded once)"""
    global _AN
    if _AN is None:
        from importlib import util
        spec = util.spec_from_file_location("an", str(Path.home() / ".claude/skills/watch/scripts/analyze.py"))
        _AN = util.module_from_spec(spec)
        spec.loader.exec_module(_AN)
    return _AN.draw_label(img, text, scale=2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", nargs="?", default="", help="single-clip mode")
    ap.add_argument("--segments", default="")
    ap.add_argument("--shots", default="", help="multi-clip mode: raw/<job>/shots.json")
    ap.add_argument("--job", required=True)
    ap.add_argument("--hits", default="", help="music hit times on the OUTPUT timeline (from the style preset)")
    ap.add_argument("--target", type=float, default=0, help="target length (s), e.g. the music length")
    a = ap.parse_args()

    segs = []   # (video, in, out, speed-label, on-screen length, transition)
    stabbed = set()   # shots that will be stabilised: frame-difference "movement" there is mostly shake
    if a.shots:
        import sys
        sys.path.insert(0, str(Path(__file__).parent))
        import shots as S
        d = S.load(a.shots)
        rows_t = S.timeline(d)
        for sh, r_ in zip(d["shots"], rows_t):
            spl = "ramp" if sh.get("ramp") else f"{sh.get('speed', 1):g}x"
            segs.append((str(S.clip_path(d, sh)), sh["in"], sh["out"], spl, r_["len"], sh.get("transition", "cut"),
                         Path(sh["clip"]).stem[:10], r_["start"]))
            stabbed.add(len(segs) - 1) if sh.get("stab") else None
    else:
        for p in a.segments.split(","):
            sp = 1.0
            if "@" in p:
                p, sp = p.split("@"); sp = float(sp)
            x, y = p.split("-")
            segs.append((a.video, float(x), float(y), f"{sp:g}x", (float(y) - float(x)) / sp, "cut", "", None))
    hits = [float(h) for h in a.hits.split(",") if h.strip()]
    out = STUDIO / "edits" / a.job / "brief"
    out.mkdir(parents=True, exist_ok=True)

    rows, table, warns, t_out = [], [], [], 0.0
    sharps = []
    for i, (vid, x, y, spl, L, trans, cname, tstart) in enumerate(segs):
        if tstart is not None:
            t_out = tstart   # real timeline (xfade transitions overlap shots)
        fi, fm, fo, fa = grab(vid, x + 0.03), grab(vid, (x + y) / 2), grab(vid, y - 0.03), grab(vid, y + 0.3)
        sharps.append((sharp(fi), sharp(fm), sharp(fo)))
        row = [label(fi, f"S{i + 1} IN {x:.2f}"), label(fm, f"MID {cname}"), label(fo, f"OUT {y:.2f}"), label(fa // 2, "AFTER")]
        rows.append(np.hstack([np.pad(r, ((3, 3), (3, 3), (0, 0))) for r in row]))
        cut = t_out + L
        hit = min(hits, key=lambda h: abs(h - cut)) if hits and i < len(segs) - 1 else None
        table.append((i + 1, x, y, spl, t_out, cut, L, hit, cname, trans))
        if L < 1.0:
            warns.append(f"S{i + 1}: only {L:.2f}s on screen - transitions will eat most of it (shorten transitions to ~0.15 s)")
        mi, mo = motion(vid, x + 0.1), motion(vid, y - 0.1)
        if i in stabbed:
            mi = mo = 0
        if mo > 12:
            warns.append(f"S{i + 1}: big movement at the OUT point ({mo:.0f}) - cut may land mid-gesture; check OUT/AFTER frames")
        if mi > 12:
            warns.append(f"S{i + 1}: big movement at the IN point ({mi:.0f}) - shot starts mid-gesture")
        t_out = cut
    med = np.median([s[1] for s in sharps])
    for i, (si, sm, so) in enumerate(sharps):
        if si < 0.45 * med:
            warns.append(f"S{i + 1}: IN frame is soft/blurry")
        if so < 0.45 * med:
            warns.append(f"S{i + 1}: OUT frame is soft/blurry")
    if a.target and abs(t_out - a.target) > 0.4:
        warns.append(f"total {t_out:.2f}s vs target {a.target:.2f}s ({t_out - a.target:+.2f}s)")

    w = max(r.shape[1] for r in rows)
    img = np.vstack([np.pad(r, ((0, 0), (0, w - r.shape[1]), (0, 0))) for r in rows])
    subprocess.run([FFMPEG, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{img.shape[1]}x{img.shape[0]}",
                    "-i", "-", "-q:v", "3", "-update", "1", str(out / "brief.jpg")], input=img.tobytes())

    md = [f"# Edit brief - {a.job}", "", f"Total length **{t_out:.2f}s**" + (f" (target {a.target:.2f}s)" if a.target else ""), "",
          "| shot | clip | source | speed | into shot | on screen | length | cut vs nearest music hit |",
          "|---|---|---|---|---|---|---|---|"]
    for n, x, y, spl, s0, s1, L, hit, cname, trans in table:
        hs = f"{hit:.2f}s ({s1 - hit:+.2f}s)" if hit is not None else "-"
        md.append(f"| S{n} | {cname or '-'} | {x:.2f}-{y:.2f}s | {spl} | {trans} | {s0:.2f}-{s1:.2f}s | {L:.2f}s | {hs} |")
    md += ["", "## Warnings", ""] + ([f"- {w_}" for w_ in warns] or ["- none"])
    md += ["", "Image: brief.jpg - each row = IN | MIDDLE | OUT | 0.3 s AFTER the out point (what we cut away from)."]
    (out / "brief.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
