"""
Automatic colour match: make SOURCE footage look like the REFERENCE, as a 3D LUT (.cube).

  python colormatch.py --ref <reference.mp4> --src <raw.mp4> --out <file.cube>
        [--segments "0-1.9,3.2-5.4"] [--strength 0.85] [--preview <preview.jpg>]

How: sample sharp frames from both, convert to CIELAB.
  - Lightness: quantile (tone-curve) mapping -> matches shadows, midtones, highlights
  - Colour a/b: mean shift + spread scaling (Reinhard transfer) -> matches tint + saturation
Blended with identity by --strength so content differences (e.g. a pink curtain) don't over-correct.
Then the LUT is verified on the sampled frames and the before/after numbers are printed.
Apply with ffmpeg:  -vf lut3d=file=<file.cube>   (prepare.py --lut <file.cube>)
"""
import argparse
import json
import subprocess
from pathlib import Path

import numpy as np

STUDIO = Path.home() / "Documents" / "Reel Studio"
FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"
W, H = 180, 320


# ------------------------------------------------------------ colour maths (sRGB D65 <-> CIELAB)
def srgb_to_lin(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def lin_to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


M = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]])
MI = np.linalg.inv(M)
WP = np.array([0.95047, 1.0, 1.08883])


def rgb_to_lab(rgb):
    xyz = srgb_to_lin(rgb) @ M.T / WP
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def lab_to_rgb(lab):
    fy = (lab[..., 0] + 16) / 116
    fx, fz = fy + lab[..., 1] / 500, fy - lab[..., 2] / 200
    f = np.stack([fx, fy, fz], -1)
    xyz = np.where(f ** 3 > 216 / 24389, f ** 3, (116 * f - 16) / (24389 / 27)) * WP
    return lin_to_srgb(xyz @ MI.T)


# ------------------------------------------------------------ sampling
def duration(v):
    return float(subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(v)],
                                capture_output=True, text=True).stdout.strip())


def frame(v, t):
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    import hdr
    raw = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{t:.3f}", "-i", str(v), "-frames:v", "1", "-vf",
                          f"{hdr.vf(v)}scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    if len(raw) < W * H * 3:
        return None
    return np.frombuffer(raw[:W * H * 3], np.uint8).reshape(H, W, 3).astype(np.float32) / 255


def sharpness(img):
    g = img @ np.array([0.299, 0.587, 0.114])
    return float((-4 * g[1:-1, 1:-1] + g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]).var())


def sample(v, ranges, n=16):
    if not ranges:
        d = duration(v)
        ranges = [(0.05 * d, 0.95 * d)]
    total = sum(b - a for a, b in ranges)
    ts = []
    for a, b in ranges:
        k = max(2, round(n * (b - a) / total))
        ts += list(np.linspace(a + 0.1 * (b - a), b - 0.1 * (b - a), k))
    frames = [f for f in (frame(v, t) for t in ts) if f is not None]
    sh = np.array([sharpness(f) for f in frames])
    keep = [f for f, s in zip(frames, sh) if s >= 0.5 * np.median(sh)]  # drop transition/blur frames
    return keep


def stats(frames):
    out = []
    for f in frames:
        f = f * 255
        g = f @ np.array([0.299, 0.587, 0.114])
        mx, mn = f.max(2), f.min(2)
        out.append((g.mean(), g.std(), ((mx - mn) / (mx + 1e-6)).mean() * 255, np.percentile(g, 5),
                    np.percentile(g, 95), f[..., 0].mean() - f[..., 2].mean()))
    return dict(zip(["bright", "contrast", "sat", "shadows", "highlights", "warmth"], np.array(out).mean(0).round(0)))


# ------------------------------------------------------------ transfer
def build_transfer(src_frames, ref_frames, strength):
    S = rgb_to_lab(np.concatenate([f.reshape(-1, 3) for f in src_frames]))
    R = rgb_to_lab(np.concatenate([f.reshape(-1, 3) for f in ref_frames]))
    qs = np.array([0, 1, 2, 5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 98, 99, 100])
    sq, rq = np.percentile(S[:, 0], qs), np.percentile(R[:, 0], qs)
    sq = np.maximum.accumulate(sq + np.arange(len(sq)) * 1e-4)  # strictly increasing
    ms, ss = S[:, 1:].mean(0), S[:, 1:].std(0) + 1e-6
    mr, sr = R[:, 1:].mean(0), R[:, 1:].std(0) + 1e-6
    scale = np.clip(sr / ss, 0.25, 1.6)   # strong casts / oversaturated clips need deep reduction

    def apply(lab):
        L = lab[..., 0]
        Lm = np.interp(L, sq, rq)
        ab = (lab[..., 1:] - ms) * scale + mr
        out = np.empty_like(lab)
        out[..., 0] = L + strength * (Lm - L)
        out[..., 1:] = lab[..., 1:] + strength * (ab - lab[..., 1:])
        return out

    info = {"L_src_q": sq.round(1).tolist(), "L_ref_q": rq.round(1).tolist(),
            "ab_shift": (mr - ms).round(2).tolist(), "ab_scale": scale.round(3).tolist(), "strength": strength}
    return apply, info


def write_cube(apply, path, n=33):
    r = np.linspace(0, 1, n)
    b, g, rr = np.meshgrid(r, r, r, indexing="ij")  # .cube order: R changes fastest
    rgb = np.stack([rr, g, b], -1).reshape(-1, 3)
    out = np.clip(lab_to_rgb(apply(rgb_to_lab(rgb))), 0, 1)
    with open(path, "w") as f:
        f.write(f'TITLE "Reel Studio colour match"\nLUT_3D_SIZE {n}\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n')
        f.write("\n".join(f"{x:.6f} {y:.6f} {z:.6f}" for x, y, z in out))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True)
    ap.add_argument("--src", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--segments", default="", help="source ranges to sample (the parts you'll use)")
    ap.add_argument("--ref-segments", default="")
    ap.add_argument("--strength", type=float, default=0.85)
    ap.add_argument("--preview", default="")
    ap.add_argument("--shots", default="", help="multi-clip mode: shots.json -> one LUT per clip in --outdir")
    ap.add_argument("--outdir", default="")
    a = ap.parse_args()
    parse = lambda s: [tuple(float(x) for x in p.split("@")[0].split("-")) for p in s.split(",") if "-" in p]

    if a.shots:
        import sys
        sys.path.insert(0, str(Path(__file__).parent))
        import shots as S
        d = S.load(a.shots)
        out = Path(a.outdir)
        out.mkdir(parents=True, exist_ok=True)
        ref = sample(a.ref, parse(a.ref_segments))
        rs = stats(ref)
        per = {}
        for s in d["shots"]:
            per.setdefault(str(S.clip_path(d, s)), []).append((s["in"], s["out"]))
        keys = list(rs)
        print(f"{'':22}" + "".join(f"{k:>11}" for k in keys))
        print(f"{'reference':22}" + "".join(f"{int(v):>11}" for v in rs.values()))
        afters = []
        for clip, rng in per.items():
            src = sample(clip, rng, n=10)
            apply, info = build_transfer(src, ref, a.strength)
            write_cube(apply, out / f"{Path(clip).stem}.cube")
            after = [np.clip(lab_to_rgb(apply(rgb_to_lab(f))), 0, 1) for f in src]
            bs, as_ = stats(src), stats(after)
            afters.append(as_)
            name = Path(clip).stem[:14]
            print(f"{name + ' before':22}" + "".join(f"{int(v):>11}" for v in bs.values()))
            print(f"{name + ' after':22}" + "".join(f"{int(v):>11}" for v in as_.values()))
        spread = {k: int(max(x[k] for x in afters) - min(x[k] for x in afters)) for k in keys}
        print(f"{'spread between clips':22}" + "".join(f"{v:>11}" for v in spread.values()))
        print("(spread = how differently the clips look after matching; < ~12 on each column is consistent)")
        return

    ref = sample(a.ref, parse(a.ref_segments))
    src = sample(a.src, parse(a.segments))
    apply, info = build_transfer(src, ref, a.strength)
    write_cube(apply, a.out)
    after = [np.clip(lab_to_rgb(apply(rgb_to_lab(f))), 0, 1) for f in src]
    rs, bs, as_ = stats(ref), stats(src), stats(after)
    print(f"{'':12}" + "".join(f"{k:>11}" for k in rs))
    for name, s in (("reference", rs), ("before", bs), ("after LUT", as_)):
        print(f"{name:12}" + "".join(f"{int(v):>11}" for v in s.values()))
    Path(a.out).with_suffix(".json").write_text(json.dumps({"reference": {k: int(v) for k, v in rs.items()},
                                                            "before": {k: int(v) for k, v in bs.items()},
                                                            "after": {k: int(v) for k, v in as_.items()}, **info}, indent=1))
    if a.preview:
        k = len(src) // 2
        row = np.hstack([ref[min(k, len(ref) - 1)], src[k], after[k]])
        img = (np.clip(row, 0, 1) * 255).astype(np.uint8)
        subprocess.run([FFMPEG, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{img.shape[1]}x{img.shape[0]}",
                        "-i", "-", "-update", "1", a.preview], input=img.tobytes())
        print(f"preview (reference | before | after): {a.preview}")


if __name__ == "__main__":
    main()
