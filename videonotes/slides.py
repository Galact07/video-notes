"""Render Notes as a PowerPoint deck (revision slides)."""

from __future__ import annotations

import re

from PIL import Image as PILImage
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Emu, Inches, Pt

from .frames import Frame
from .notes import Notes
from .transcript import fmt_time

INK = RGBColor(0x1D, 0x23, 0x30)
MUTED = RGBColor(0x5C, 0x64, 0x75)
ACCENT = RGBColor(0x33, 0x55, 0xD1)
W, H = Inches(13.333), Inches(7.5)


def _plain(text: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*|`([^`]+)`", lambda m: m.group(1) or m.group(2), text)


def _text(slide, left, top, width, height, paras, size=18, color=INK, bold=False):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    for i, p in enumerate(paras):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.text = _plain(p)
        para.space_after = Pt(8)
        for r in para.runs:
            r.font.size = Pt(size)
            r.font.color.rgb = color
            r.font.bold = bold
    return box


def _title(slide, text, kicker=None):
    if kicker:
        _text(slide, Inches(0.7), Inches(0.35), Inches(12), Inches(0.4), [kicker], 12, ACCENT, True)
    _text(slide, Inches(0.7), Inches(0.7), Inches(12), Inches(1.0), [text], 30, INK, True)


def _bullets(slide, items, top=Inches(1.9), size=18):
    _text(slide, Inches(0.8), top, Inches(11.8), H - top - Inches(0.5),
          [f"• {i}" for i in items], size)


def render_pptx(notes: Notes, frames: list[Frame], meta: dict, duration: float, path: str) -> str:
    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H
    blank = prs.slide_layouts[6]
    by_id = {f.id: f for f in frames}
    ov = notes.overview

    s = prs.slides.add_slide(blank)
    _text(s, Inches(0.8), Inches(2.2), Inches(11.7), Inches(1.8), [ov.title], 40, INK, True)
    _text(s, Inches(0.8), Inches(4.0), Inches(11.7), Inches(1.0), [ov.one_line_summary], 20, MUTED)
    meta_line = " · ".join(x for x in [meta.get("channel"), f"{fmt_time(duration)} video"] if x)
    _text(s, Inches(0.8), Inches(5.2), Inches(11.7), Inches(0.5), [meta_line], 14, MUTED)

    s = prs.slides.add_slide(blank)
    _title(s, "Key takeaways")
    _bullets(s, ov.key_takeaways[:8], size=17)

    for n, sec in enumerate(notes.sections, 1):
        s = prs.slides.add_slide(blank)
        _title(s, f"{n}. {sec.title}", kicker=fmt_time(sec.start_seconds))
        points = sec.key_points[:6] or [sec.summary]
        _bullets(s, points)
        if sec.steps:
            s = prs.slides.add_slide(blank)
            _title(s, f"{sec.title}: steps", kicker=fmt_time(sec.start_seconds))
            _text(s, Inches(0.8), Inches(1.9), Inches(11.8), Inches(5),
                  [f"{i}. {st}" for i, st in enumerate(sec.steps[:9], 1)], 17)
        for shot in sec.screenshots:
            fr = by_id.get(shot.frame_id)
            if not fr:
                continue
            s = prs.slides.add_slide(blank)
            _title(s, sec.title, kicker=fmt_time(fr.t))
            with PILImage.open(fr.path) as im:
                iw, ih = im.size
            max_w, max_h = Inches(11.5), Inches(4.6)
            scale = min(max_w / iw, max_h / ih)
            w, h = Emu(int(iw * scale)), Emu(int(ih * scale))
            s.shapes.add_picture(fr.path, (W - w) // 2, Inches(1.7), w, h)
            _text(s, Inches(0.8), Inches(1.75) + h, Inches(11.7), Inches(0.9), [shot.caption], 14, MUTED)

    if ov.review_questions:
        s = prs.slides.add_slide(blank)
        _title(s, "Test yourself")
        _bullets(s, [q.question for q in ov.review_questions[:7]], size=17)

    prs.save(path)
    return path
