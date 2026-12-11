"""
Colour-fidelity test: known colour patches -> engine -> decode the result the way a phone does (by its colour tags)
-> compare. Prints the error per patch (0-255 RGB units; < 3 is invisible).

  python colortest.py make            # builds raw/_colortest/source.mp4 (iPhone-like: H.264, BT.709, limited range)
  python colortest.py measure <video> # decodes by tags, compares to the true patch colours
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

STUDIO = Path.home() / "Documents" / "Reel Studio"
FF = "ffmpeg"
FP = "ffprobe"
PATCHES = {"skin light": (233, 188, 160), "skin dark": (141, 85, 60), "red": (200, 30, 40), "green": (40, 170, 70),
           "blue": (30, 70, 190), "shadow": (22, 22, 26), "mid grey": (128, 128, 128), "highlight": (235, 235, 230)}
W, H = 1080, 1920


def layout():
    out, cols = {}, 2
    for i, name in enumerate(PATCHES):
        r, c = divmod(i, cols)
        out[name] = (c * W // cols, r * H // 4, W // cols, H // 4)
    return out


def make():
    img = np.zeros((H, W, 3), np.uint8)
    for name, (x, y, w, h) in layout().items():
        img[y:y + h, x:x + w] = PATCHES[name]
    d = STUDIO / "raw" / "_colortest"
    d.mkdir(parents=True, exist_ok=True)
    subprocess.run([FF, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", "30", "-i", "-",
                    "-f", "lavfi", "-i", "sine=f=440:d=3", "-t", "3",
                    "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-crf", "10",
                    "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
                    "-c:a", "aac", "-shortest", str(d / "source.mp4")], input=(img.tobytes() * 90), check=True)
    print(d / "source.mp4")


def decode(video, t=1.5):
    s = json.loads(subprocess.run([FP, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                   "stream=pix_fmt,color_space,color_range", "-of", "json", str(video)],
                                  capture_output=True, text=True).stdout)["streams"][0]
    rng = "pc" if s.get("color_range") == "pc" or s.get("pix_fmt", "").startswith("yuvj") else "tv"
    mat = {"bt709": "bt709", "bt470bg": "bt601", "smpte170m": "bt601"}.get(s.get("color_space"), "bt601")
    raw = subprocess.run([FF, "-v", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1", "-vf",
                          f"scale={W}:{H}:in_color_matrix={mat}:in_range={rng}:flags=bicubic,format=rgb24",
                          "-f", "rawvideo", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(H, W, 3).astype(float), s, mat, rng


def measure(video):
    img, s, mat, rng = decode(video)
    print(f"{Path(video).name}: {s.get('pix_fmt')} space={s.get('color_space')} range={s.get('color_range')} "
          f"-> decoded as {mat}/{rng}")
    errs = []
    for name, (x, y, w, h) in layout().items():
        got = img[y + h // 4:y + 3 * h // 4, x + w // 4:x + 3 * w // 4].reshape(-1, 3).mean(0)
        e = np.abs(got - PATCHES[name]).max()
        errs.append(e)
        print(f"  {name:11} want {PATCHES[name]} got {tuple(int(round(v)) for v in got)}  err {e:.1f}")
    print(f"  WORST ERROR {max(errs):.1f}  (<3 invisible, 3-6 subtle, >6 visible)")
    return max(errs)


if __name__ == "__main__":
    make() if sys.argv[1] == "make" else measure(sys.argv[2])
