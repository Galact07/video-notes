"""Render Notes as a clean, printable study PDF."""

from __future__ import annotations

import datetime as dt
import os
import re
import textwrap
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm, mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Frame as RLFrame, Image,
                                KeepTogether, NextPageTemplate, PageBreak, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle, XPreformatted)
from reportlab.platypus.tableofcontents import TableOfContents

from .frames import Frame
from .notes import Notes, Section
from .transcript import fmt_time

INK = colors.HexColor("#1d2330")
MUTED = colors.HexColor("#5c6475")
ACCENT = colors.HexColor("#3355d1")
ACCENT_SOFT = colors.HexColor("#eef2fd")
RULE = colors.HexColor("#dde1ea")
CODE_BG = colors.HexColor("#f4f5f8")
TIP_BG = colors.HexColor("#fff8e6")
TIP_EDGE = colors.HexColor("#e0a100")

PAGE_W, PAGE_H = A4
MARGIN = 2 * cm
CONTENT_W = PAGE_W - 2 * MARGIN


def _register_fonts() -> tuple[str, str, str]:
    """DejaVu covers far more scripts than the built-in Helvetica (accents,
    Cyrillic, Greek, symbols). Fall back to Helvetica if it is not installed."""
    candidates = [
        "/usr/share/fonts/truetype/dejavu",
        "/Library/Fonts", os.path.expanduser("~/Library/Fonts"),
        "C:/Windows/Fonts",
        os.path.join(os.path.dirname(__file__), "fonts"),
    ]
    for d in candidates:
        reg, bold, mono = (os.path.join(d, f) for f in
                           ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSansMono.ttf"))
        if all(os.path.exists(p) for p in (reg, bold, mono)):
            pdfmetrics.registerFont(TTFont("Body", reg))
            pdfmetrics.registerFont(TTFont("Body-Bold", bold))
            pdfmetrics.registerFont(TTFont("Mono", mono))
            pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-Bold",
                                          italic="Body", boldItalic="Body-Bold")
            return "Body", "Body-Bold", "Mono"
    return "Helvetica", "Helvetica-Bold", "Courier"


BODY, BOLD, MONO = _register_fonts()


def _styles() -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("base", fontName=BODY, fontSize=10.2, leading=15, textColor=INK,
                          alignment=TA_LEFT)
    s = {
        "body": base,
        "muted": ParagraphStyle("muted", parent=base, textColor=MUTED, fontSize=9.5, leading=13.5),
        "small": ParagraphStyle("small", parent=base, textColor=MUTED, fontSize=8.5, leading=11.5),
        "summary": ParagraphStyle("summary", parent=base, fontSize=10.6, leading=16,
                                  textColor=colors.HexColor("#323a4c")),
        "cover_title": ParagraphStyle("cover_title", parent=base, fontName=BOLD, fontSize=26,
                                      leading=32, spaceAfter=10),
        "cover_sub": ParagraphStyle("cover_sub", parent=base, fontSize=12.5, leading=18,
                                    textColor=MUTED),
        "h1": ParagraphStyle("h1", parent=base, fontName=BOLD, fontSize=17, leading=22,
                             spaceBefore=4, spaceAfter=2),
        "h2": ParagraphStyle("h2", parent=base, fontName=BOLD, fontSize=12, leading=16,
                             spaceBefore=10, spaceAfter=4, textColor=ACCENT, keepWithNext=1),
        "h3": ParagraphStyle("h3", parent=base, fontName=BOLD, fontSize=10.6, leading=15,
                             spaceBefore=8, spaceAfter=2, keepWithNext=1),
        "bullet": ParagraphStyle("bullet", parent=base, leftIndent=14, bulletIndent=3,
                                 spaceAfter=3),
        "caption": ParagraphStyle("caption", parent=base, fontSize=9, leading=12.5,
                                  textColor=MUTED, spaceBefore=3),
        "code": ParagraphStyle("code", parent=base, fontName=MONO, fontSize=8.4, leading=11.5),
        "toc1": ParagraphStyle("toc1", parent=base, fontSize=10.5, leading=17),
    }
    return s


ST = _styles()


def _md(text: str) -> str:
    """Escape for ReportLab and support **bold** and `code` from the notes."""
    t = escape(text.strip())
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"`([^`]+)`", rf'<font name="{MONO}" size="9">\1</font>', t)
    return t


def _bullets(items, style="bullet", marker="•") -> list:
    return [Paragraph(_md(i), ST[style], bulletText=marker) for i in items if i.strip()]


def _numbered(items) -> list:
    return [Paragraph(_md(i), ST["bullet"], bulletText=f"{n}.")
            for n, i in enumerate(items, 1) if i.strip()]


def _box(flowables, bg, edge=None, pad=9) -> Table:
    t = Table([[flowables]], colWidths=[CONTENT_W])
    style = [("BACKGROUND", (0, 0), (-1, -1), bg),
             ("LEFTPADDING", (0, 0), (-1, -1), pad + 3), ("RIGHTPADDING", (0, 0), (-1, -1), pad),
             ("TOPPADDING", (0, 0), (-1, -1), pad), ("BOTTOMPADDING", (0, 0), (-1, -1), pad)]
    if edge:
        style.append(("LINEBEFORE", (0, 0), (0, -1), 3, edge))
    t.setStyle(TableStyle(style))
    return t


def _code_block(code: str) -> Table:
    wrapped = "\n".join(
        textwrap.fill(line, 96, subsequent_indent="  ", drop_whitespace=False) if line else ""
        for line in code.rstrip().split("\n")
    )
    return _box([XPreformatted(escape(wrapped), ST["code"])], CODE_BG, pad=8)


class _Doc(BaseDocTemplate):
    def __init__(self, path, title, **kw):
        super().__init__(path, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN,
                         topMargin=MARGIN, bottomMargin=MARGIN, title=title,
                         author="Video Notes", **kw)
        frame = RLFrame(MARGIN, MARGIN, CONTENT_W, PAGE_H - 2 * MARGIN, id="f")
        self.addPageTemplates([
            PageTemplate("cover", [frame]),
            PageTemplate("body", [frame], onPage=self._footer),
        ])
        self._short_title = title if len(title) < 70 else title[:67] + "…"

    def _footer(self, canv, doc):
        canv.saveState()
        canv.setStrokeColor(RULE)
        canv.line(MARGIN, 1.4 * cm, PAGE_W - MARGIN, 1.4 * cm)
        canv.setFont(BODY, 8)
        canv.setFillColor(MUTED)
        canv.drawString(MARGIN, 1.0 * cm, self._short_title)
        canv.drawRightString(PAGE_W - MARGIN, 1.0 * cm, str(doc.page))
        canv.restoreState()

    def afterFlowable(self, f):
        # Section headings feed the table of contents and the PDF sidebar outline.
        if isinstance(f, Paragraph) and f.style.name == "h1" and getattr(f, "_toc", None):
            text, key = f._toc
            self.notify("TOCEntry", (0, text, self.page, key))
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(text, key, level=0)


def _heading(text: str, key: str) -> Paragraph:
    p = Paragraph(f'<a name="{key}"/>{_md(text)}', ST["h1"])
    p._toc = (text, key)
    return p


def _time_link(seconds: int, url: str | None) -> str:
    label = f"▶ {fmt_time(seconds)}" if BODY == "Body" else fmt_time(seconds)
    if not url:
        return label
    sep = "&amp;" if "?" in url else "?"
    return f'<a href="{escape(url)}{sep}t={int(seconds)}s" color="#3355d1">{label}</a>'


def _screenshot(path: str, caption: str, t: float, url: str | None) -> KeepTogether:
    with PILImage.open(path) as im:
        w, h = im.size
    width = CONTENT_W
    height = width * h / w
    max_h = 11 * cm
    if height > max_h:
        width, height = width * max_h / height, max_h
    img = Image(path, width=width, height=height)
    img.hAlign = "CENTER"
    frame = Table([[img]], colWidths=[CONTENT_W])
    frame.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, RULE),
                               ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                               ("TOPPADDING", (0, 0), (-1, -1), 0),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    cap = Paragraph(f"{_time_link(int(t), url)}  ·  {_md(caption)}", ST["caption"])
    return KeepTogether([Spacer(1, 4), frame, cap, Spacer(1, 6)])


def _section(n: int, sec: Section, frames: dict[str, Frame], url: str | None) -> list:
    out: list = [CondPageBreak(6 * cm), _heading(f"{n}. {sec.title}", f"sec{n}"),
                 Paragraph(_time_link(sec.start_seconds, url), ST["muted"]), Spacer(1, 6)]
    if sec.summary:
        out.append(_box([Paragraph(_md(sec.summary), ST["summary"])], ACCENT_SOFT, ACCENT))
        out.append(Spacer(1, 4))
    if sec.key_points:
        out += [Paragraph("Key points", ST["h2"]), *_bullets(sec.key_points)]

    # Each screenshot goes under the subsection it belongs to in time.
    shots = sorted(((frames[s.frame_id], s.caption) for s in sec.screenshots
                    if s.frame_id in frames), key=lambda x: x[0].t)
    subs = sorted(sec.subsections, key=lambda s: s.start_seconds)
    starts = [s.start_seconds for s in subs] + [float("inf")]

    def shots_between(lo, hi):
        return [_screenshot(f.path, cap, f.t, url) for f, cap in shots if lo <= f.t < hi]

    out += shots_between(float("-inf"), starts[0])
    for i, sub in enumerate(subs):
        out.append(Paragraph(_md(sub.heading), ST["h3"]))
        out += _bullets(sub.bullets)
        out += shots_between(sub.start_seconds, starts[i + 1])

    if sec.steps:
        out += [Paragraph("Step by step", ST["h2"]), *_numbered(sec.steps)]
    if sec.code_snippets:
        out.append(Paragraph("Code &amp; commands", ST["h2"]))
        for c in sec.code_snippets:
            label = f"<b>{escape(c.language)}</b> — " if c.language else ""
            out.append(KeepTogether([Paragraph(label + _md(c.explanation), ST["muted"]),
                                     Spacer(1, 3), _code_block(c.code), Spacer(1, 6)]))
    if sec.examples:
        out += [Paragraph("Examples", ST["h2"]), *_bullets(sec.examples)]
    if sec.tips:
        out += [Spacer(1, 6), _box([Paragraph("<b>Tips &amp; watch-outs</b>", ST["body"]),
                                    Spacer(1, 3), *_bullets(sec.tips)], TIP_BG, TIP_EDGE)]
    if sec.terms:
        out += [Paragraph("Terms", ST["h2"]), _terms_table(sec.terms)]
    out.append(Spacer(1, 14))
    return out


def _terms_table(terms) -> Table:
    rows = [[Paragraph(f"<b>{_md(t.term)}</b>", ST["body"]), Paragraph(_md(t.definition), ST["body"])]
            for t in terms]
    t = Table(rows, colWidths=[4.6 * cm, CONTENT_W - 4.6 * cm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
                           ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return t


def _cover(notes: Notes, meta: dict, duration: float) -> list:
    ov = notes.overview
    facts = []
    if meta.get("channel"):
        facts.append(escape(meta["channel"]))
    facts.append(f"{fmt_time(duration)} video")
    facts.append(f"{len(notes.sections)} sections")
    facts.append(f"Notes made {dt.date.today():%d %b %Y}")
    out = [Spacer(1, 2.2 * cm),
           Paragraph("VIDEO NOTES", ParagraphStyle("kicker", parent=ST["small"], textColor=ACCENT,
                                                   fontName=BOLD, fontSize=9, spaceAfter=10)),
           Paragraph(_md(ov.title), ST["cover_title"]),
           Paragraph(_md(ov.one_line_summary), ST["cover_sub"]),
           Spacer(1, 10),
           Paragraph("  ·  ".join(facts), ST["muted"])]
    if meta.get("url"):
        out.append(Paragraph(f'<a href="{escape(meta["url"])}" color="#3355d1">{escape(meta["url"])}</a>',
                             ST["muted"]))
    out += [Spacer(1, 18),
            _box([Paragraph("<b>At a glance</b>", ST["body"]), Spacer(1, 4),
                  Paragraph(_md(ov.overview), ST["summary"]), Spacer(1, 6),
                  Paragraph(f"<b>Who it's for:</b> {_md(ov.who_is_it_for)}", ST["body"])],
                 ACCENT_SOFT, ACCENT, pad=12),
            Spacer(1, 16),
            Paragraph("Key takeaways", ST["h2"]), *_numbered(ov.key_takeaways)]
    return out


def render_pdf(notes: Notes, frames: list[Frame], meta: dict, duration: float, path: str) -> str:
    by_id = {f.id: f for f in frames}
    url = meta.get("url")
    doc = _Doc(path, notes.overview.title)
    ov = notes.overview

    story: list = _cover(notes, meta, duration)
    story = [NextPageTemplate("body"), *story, PageBreak()]

    toc = TableOfContents(dotsMinLevel=0)
    toc.levelStyles = [ST["toc1"]]
    story += [Paragraph("Contents", ST["h1"]), Spacer(1, 8), toc, PageBreak()]

    for n, sec in enumerate(notes.sections, 1):
        story += _section(n, sec, by_id, url)

    story.append(PageBreak())
    if ov.action_items:
        story += [_heading("Action items", "actions"), Spacer(1, 6),
                  *_bullets(ov.action_items, marker="□" if BODY == "Body" else "-"), Spacer(1, 12)]
    if ov.resources_mentioned:
        story += [_heading("Resources mentioned", "resources"), Spacer(1, 6),
                  *_bullets([f"**{r.name}** — {r.note}" if r.note else f"**{r.name}**"
                             for r in ov.resources_mentioned]), Spacer(1, 12)]
    if ov.glossary:
        story += [CondPageBreak(5 * cm), _heading("Glossary", "glossary"), Spacer(1, 6),
                  _terms_table(sorted(ov.glossary, key=lambda t: t.term.lower())), Spacer(1, 12)]
    if ov.review_questions:
        story += [CondPageBreak(5 * cm), _heading("Test yourself", "review"),
                  Paragraph("Cover the answers and try to recall them first.", ST["muted"]),
                  Spacer(1, 8)]
        for i, qa in enumerate(ov.review_questions, 1):
            story.append(KeepTogether([
                Paragraph(f"<b>Q{i}. {_md(qa.question)}</b>", ST["body"]),
                Paragraph(_md(qa.answer), ParagraphStyle("ans", parent=ST["muted"], leftIndent=14,
                                                         spaceBefore=2, spaceAfter=9)),
            ]))

    doc.multiBuild(story)
    return path
