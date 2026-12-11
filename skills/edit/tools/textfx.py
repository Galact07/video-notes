"""Animated titles for ffmpeg-cut reels (stand-in for the Remotion text effects).

Usage:
  python textfx.py in.mp4 out.mp4 --text "LINE ONE|LINE TWO" --start 0.3 --dur 4 \
      --style pop|rise|type|track [--sub "small credit"] [--y 0.42] [--size 0.09] [--font Futura]

Renders an RGBA PNG sequence with Pillow (per-frame scale, blur, letter-spacing,
opacity, shadow) and composites it once with ffmpeg overlay.
"""
import argparse, json, math, shutil, subprocess, tempfile
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = {"Futura": ("/System/Library/Fonts/Supplemental/Futura.ttc", 4),  # index 4 = Condensed ExtraBold
         "Avenir": ("/System/Library/Fonts/Avenir Next.ttc", 8),  # Heavy: wide geometric, closest to reference
         "AvenirReg": ("/System/Library/Fonts/Avenir Next.ttc", 7),
         "Impact": ("/System/Library/Fonts/Supplemental/Impact.ttf", 0)}


def ease_out_back(t, s=1.7):
    t -= 1
    return t * t * ((s + 1) * t + s) + 1


def ease_out_cubic(t):
    return 1 - (1 - t) ** 3


def clamp(x):
    return max(0.0, min(1.0, x))


def anim_state(style, t, dur, n_chars, in_len=0.6, out_len=0.35):
    """Return (opacity, scale, dy_frac, blur_px, tracking_em, visible_chars) at time t (seconds from start)."""
    out = clamp((t - (dur - out_len)) / out_len)  # 0 -> 1 during exit
    fade_out = 1 - ease_out_cubic(out)
    p = clamp(t / in_len)
    if style == "pop":
        return min(1, p * 3) * fade_out, 0.6 + 0.4 * ease_out_back(p), 0, 0, 0, n_chars
    if style == "rise":
        e = ease_out_cubic(p)
        return e * fade_out, 1, (1 - e) * 0.06, (1 - e) * 14, 0, n_chars
    if style == "type":
        chars = math.ceil(n_chars * clamp(t / max(0.04 * n_chars, 0.3)))
        return fade_out, 1, 0, 0, 0, chars
    if style == "track":  # wide letter-spacing closing in, blur clearing
        e = ease_out_cubic(clamp(t / 1.2))
        return min(1, p * 2) * fade_out, 1, 0, (1 - e) * 10, (1 - e) * 0.5, n_chars
    raise ValueError(style)


def line_width(draw, text, font, tracking_px):
    return sum(draw.textlength(c, font=font) for c in text) + tracking_px * max(len(text) - 1, 0)


def draw_line(draw, text, font, cx, y, tracking_px, fill, left_x=None):
    widths = [draw.textlength(c, font=font) for c in text]
    x = left_x if left_x is not None else cx - line_width(draw, text, font, tracking_px) / 2
    for c, w in zip(text, widths):
        draw.text((x, y), c, font=font, fill=fill)
        x += w + tracking_px


def render_frame(W, H, lines, sub, font_path, idx, size_px, y_frac, state,
                 align="center", sub_font=None, sub_y=None, line_gap=1.0, shadow_k=0.55):
    op, scale, dy, blur, track_em, vis = state
    big = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if op <= 0.003 or vis <= 0:
        return big
    fs = max(8, int(size_px * scale))
    font = ImageFont.truetype(font_path, fs, index=idx)
    d = ImageDraw.Draw(big)
    y = H * (y_frac + dy) - fs * len(lines) * 0.55
    left = vis
    block_x = None
    if align == "left":  # left-aligned lines, block centred as a whole (reference title)
        block_x = W / 2 - max(line_width(d, ln, font, track_em * fs) for ln in lines) / 2
    for ln in lines:
        shown = ln[:max(0, left)]
        left -= len(ln)
        draw_line(d, shown, font, W / 2, y, track_em * fs, (255, 255, 255, 255), block_x)
        y += fs * line_gap
    if sub:
        sp, si = sub_font or (font_path, idx)
        sf = ImageFont.truetype(sp, int(size_px * (0.45 if sub_font else 0.28)), index=si)
        sy = H * sub_y if sub_y is not None else y + fs * 0.25
        draw_line(d, sub, sf, W / 2, sy, 0.08 * size_px * 0.28, (255, 255, 255, 210))
    if blur > 0.3:
        big = big.filter(ImageFilter.GaussianBlur(blur))
    shadow = big.split()[3].filter(ImageFilter.GaussianBlur(fs * 0.08)).point(lambda a: a * shadow_k)
    base = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    base.putalpha(shadow)
    base.alpha_composite(big)
    if op < 1:
        base.putalpha(base.split()[3].point(lambda a: int(a * op)))
    return base


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    n, d = s["r_frame_rate"].split("/")
    return s["width"], s["height"], float(n) / float(d)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inp"); ap.add_argument("out")
    ap.add_argument("--text", required=True); ap.add_argument("--sub", default="")
    ap.add_argument("--start", type=float, default=0.3); ap.add_argument("--dur", type=float, default=4)
    ap.add_argument("--style", default="pop", choices=["pop", "rise", "type", "track"])
    ap.add_argument("--y", type=float, default=0.42); ap.add_argument("--size", type=float, default=0.09)
    ap.add_argument("--font", default="Futura", choices=list(FONTS))
    ap.add_argument("--look", choices=["ref"], help="ref = match the reference title: Avenir Heavy, "
                    "left-aligned block, big, tight lines, faint shadow, regular-weight credit near the bottom")
    a = ap.parse_args()
    W, H, fps = probe(a.inp)
    lines = a.text.upper().split("|")
    kw = {}
    if a.look == "ref":
        a.font, a.size = "Avenir", (a.size if a.size != 0.09 else 0.125)
        kw = dict(align="left", sub_font=FONTS["AvenirReg"], sub_y=0.80, line_gap=0.98, shadow_k=0.3)
    path, idx = FONTS[a.font]
    tmp = Path(tempfile.mkdtemp())
    n = int(round(a.dur * fps))
    for i in range(n):
        st = anim_state(a.style, i / fps, a.dur, sum(map(len, lines)))
        render_frame(W, H, lines, a.sub, path, idx, a.size * W, a.y, st, **kw).save(tmp / f"t{i:05d}.png")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", a.inp, "-framerate", str(fps), "-i", str(tmp / "t%05d.png"),
                    "-filter_complex", f"[1]setpts=PTS+{a.start}/TB[t];[0][t]overlay=eof_action=pass:format=auto",
                    "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy", a.out], check=True)
    shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
