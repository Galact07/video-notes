"""
Old-vs-new render comparison: per-frame PSNR + sharpness, worst frames as side-by-side images (old | new | difference x4).

  python compare.py <old.mp4> <new.mp4> <out_dir>

PSNR > 40 dB = indistinguishable, 35-40 = differences only visible when zoomed/flickering, < 30 = visible.
"""
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

STUDIO = Path.home() / "Documents" / "Reel Studio"
FF = "ffmpeg"


def frames(v, w=540, h=960):
    raw = subprocess.run([FF, "-v", "error", "-i", str(v), "-vf", f"scale={w}:{h}:flags=area,format=rgb24", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)


def sharp(img):
    g = img.astype(float).mean(2)
    return float(np.abs(np.diff(g, axis=1)).mean() + np.abs(np.diff(g, axis=0)).mean())


def main(old, new, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    A, B = frames(old), frames(new)
    n = min(len(A), len(B))
    psnr = []
    for i in range(n):
        mse = ((A[i].astype(float) - B[i].astype(float)) ** 2).mean()
        psnr.append(99.0 if mse == 0 else 10 * np.log10(255 ** 2 / mse))
    psnr = np.array(psnr)
    sa, sb = np.mean([sharp(A[i]) for i in range(0, n, 10)]), np.mean([sharp(B[i]) for i in range(0, n, 10)])
    print(f"frames old {len(A)} new {len(B)}; PSNR mean {psnr.mean():.1f} dB, median {np.median(psnr):.1f}, "
          f"worst {psnr.min():.1f} dB at frame {int(psnr.argmin())} ({psnr.argmin() / 30:.2f}s)")
    print(f"frames below 35 dB: {int((psnr < 35).sum())} of {n}; detail/sharpness old {sa:.2f} new {sb:.2f} "
          f"({100 * (sb / sa - 1):+.1f}%)")
    worst = list(np.argsort(psnr)[:3])
    for i in worst:
        d = np.clip(np.abs(A[i].astype(int) - B[i].astype(int)) * 4, 0, 255).astype(np.uint8)
        img = np.hstack([A[i], B[i], d])
        subprocess.run([FF, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{img.shape[1]}x{img.shape[0]}",
                        "-i", "-", "-q:v", "3", str(out / f"worst_{i:04d}_{psnr[i]:.0f}dB.jpg")], input=img.tobytes())
    return psnr


if __name__ == "__main__":
    main(*sys.argv[1:4])
