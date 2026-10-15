"""Turn transcript + screenshots into structured study notes with Claude.

Long videos are split into ~25 minute parts that are processed in parallel
(each part sees its own transcript and candidate screenshots). A final call
reads every part's notes and writes the overview, takeaways, glossary and
review questions.
"""

from __future__ import annotations

import json
import math
import os
from concurrent.futures import ThreadPoolExecutor

import anthropic
from pydantic import BaseModel, ConfigDict, ValidationError

from .frames import Frame, pick_evenly, to_base64_jpeg
from .transcript import Line, fmt_time

MODEL = os.environ.get("VIDEO_NOTES_MODEL", "claude-opus-5-5")
PART_SECONDS = 25 * 60
FRAMES_PER_PART = 36


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Screenshot(_Strict):
    frame_id: str
    caption: str


class CodeSnippet(_Strict):
    language: str
    code: str
    explanation: str


class Term(_Strict):
    term: str
    definition: str


class Subsection(_Strict):
    heading: str
    start_seconds: int
    bullets: list[str]


class Section(_Strict):
    title: str
    start_seconds: int
    summary: str
    key_points: list[str]
    subsections: list[Subsection]
    steps: list[str]
    code_snippets: list[CodeSnippet]
    examples: list[str]
    tips: list[str]
    terms: list[Term]
    screenshots: list[Screenshot]


class PartNotes(_Strict):
    sections: list[Section]


class Resource(_Strict):
    name: str
    note: str


class QA(_Strict):
    question: str
    answer: str


class Overview(_Strict):
    title: str
    one_line_summary: str
    overview: str
    who_is_it_for: str
    key_takeaways: list[str]
    action_items: list[str]
    resources_mentioned: list[Resource]
    glossary: list[Term]
    review_questions: list[QA]


class Notes(_Strict):
    overview: Overview
    sections: list[Section]


PART_SYSTEM = """You are an expert note-taker. You turn a section of a video into the study notes a top student would write: someone who wants to never rewatch the video, yet re-learn everything from the notes in minutes.

Principles:
- Notes, not a transcript. Compress hard: drop filler, repetition, self-promotion and sponsor reads. Keep every substantive idea, fact, number, name, definition, command, step, example and warning.
- Organise by topic, not by sentence order. Typically 1-4 sections per part, each one coherent topic with a clear, specific title (not "Introduction" if you can say what it introduces).
- Bullets are short, concrete and self-contained; bold (**like this**) the one or two words that matter most in a bullet. Explain the "why" when the speaker gives one.
- `steps`: an ordered procedure when the video shows how to do something; otherwise empty.
- `code_snippets`: code, commands, prompts, formulas or config shown on screen or dictated, reproduced exactly; otherwise empty.
- `tips`: tips, warnings, gotchas and common mistakes.
- `examples`: concrete examples or analogies the speaker uses to explain an idea.
- `terms`: jargon a newcomer would need defined.
- start_seconds values come from the transcript timestamps.
- Screenshots: choose frames that carry information the text cannot: slides, diagrams, charts, code, UI states, whiteboards, demos. Skip talking heads, intros and near-duplicates. About one per 2-4 minutes when the visuals are rich, none when they are not. The caption says what the reader should notice. Use only frame_ids from the list provided.
- Use empty lists for anything that does not apply. Never invent content that is not in the video."""

OVERVIEW_SYSTEM = """You write the front and back matter of a study-notes PDF for a video, given the section-by-section notes already written. Be concrete and specific to this video; no generic advice.
- one_line_summary: one sentence.
- overview: one paragraph (3-6 sentences) on what the video covers and its main argument or outcome.
- who_is_it_for: one sentence.
- key_takeaways: the 5-10 most important things to remember, each one a full, specific sentence.
- action_items: concrete things the viewer can do next, drawn from the video; empty if none.
- resources_mentioned: tools, books, links, people or products the video mentions, with a short note on why.
- glossary: the important terms across the whole video, deduplicated, alphabetical.
- review_questions: 5-10 questions that test real understanding (not trivia), with short answers."""


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(max_retries=4, timeout=900)


def _ask(client, system: str, content: list, schema: type[BaseModel], effort: str) -> BaseModel:
    last_err = None
    for _ in range(2):
        with client.beta.messages.stream(
            model=MODEL,
            max_tokens=64000,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_config={
                "effort": effort,
                "format": {"type": "json_schema", "schema": schema.model_json_schema()},
            },
            # If a safety classifier declines, retry on Anthropic's recommended fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            msg = stream.get_final_message()
        if msg.stop_reason == "refusal":
            raise RuntimeError("Claude declined to process this part of the video")
        text = "".join(b.text for b in msg.content if b.type == "text")
        try:
            return schema.model_validate(json.loads(text))
        except (json.JSONDecodeError, ValidationError) as e:
            last_err = e  # usually a max_tokens cut-off; one retry
    raise RuntimeError(f"Could not parse notes from Claude: {last_err}")


def _split_parts(blocks: list[Line], duration: float) -> list[tuple[float, float, list[Line]]]:
    n = max(1, math.ceil(duration / PART_SECONDS))
    size = duration / n
    parts = []
    for i in range(n):
        lo, hi = i * size, (i + 1) * size if i < n - 1 else float("inf")
        chunk = [b for b in blocks if lo <= b.start < hi]
        if chunk:
            parts.append((lo, min(hi, duration), chunk))
    return parts


def _part_content(meta: dict, idx: int, total: int, lo: float, hi: float,
                  lines: list[Line], frames: list[Frame], language: str) -> list:
    content: list = []
    if frames:
        content.append({"type": "text", "text": "Candidate screenshots from this part of the video:"})
        for fr in frames:
            content.append({"type": "text", "text": f"{fr.id} @ {fmt_time(fr.t)}"})
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/jpeg", "data": to_base64_jpeg(fr.path)}})

    chapters = [c for c in meta.get("chapters", []) if lo <= c["start_time"] < hi]
    transcript = "\n".join(f"[{fmt_time(b.start)}|{int(b.start)}s] {b.text}" for b in lines)
    content.append({"type": "text", "text": (
        f"Video: {meta['title']}" + (f" by {meta['channel']}" if meta.get("channel") else "") + "\n"
        + (f"Creator's chapters in this part: {json.dumps(chapters)}\n" if chapters else "")
        + f"\nThis is part {idx + 1} of {total}, covering {fmt_time(lo)}-{fmt_time(hi)}.\n"
        f"<transcript>\n{transcript}\n</transcript>\n\n"
        f"Write the study notes for this part in {language}. "
        "Timestamps in the transcript are shown as [h:mm:ss|seconds]; use the seconds for start_seconds."
    )})
    return content


def make_notes(meta: dict, blocks: list[Line], frames: list[Frame], duration: float,
               language: str = "English", log=lambda *a, **k: None) -> Notes:
    client = _client()
    parts = _split_parts(blocks, duration)
    done = 0

    def run(i_part):
        nonlocal done
        i, (lo, hi, lines) = i_part
        part_frames = pick_evenly([f for f in frames if lo <= f.t < hi], FRAMES_PER_PART)
        content = _part_content(meta, i, len(parts), lo, hi, lines, part_frames, language)
        result = _ask(client, PART_SYSTEM, content, PartNotes, effort="medium")
        valid = {f.id for f in part_frames}
        for s in result.sections:
            s.screenshots = [sc for sc in s.screenshots if sc.frame_id in valid]
        done += 1
        log(f"Writing notes… part {done} of {len(parts)} done", progress=done / (len(parts) + 1))
        return result

    log(f"Writing notes for {len(parts)} part(s) with Claude", progress=0)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, enumerate(parts)))
    sections = sorted((s for r in results for s in r.sections), key=lambda s: s.start_seconds)

    log("Writing summary, key takeaways and review questions")
    digest = [s.model_dump(exclude={"screenshots"}) for s in sections]
    overview = _ask(client, OVERVIEW_SYSTEM, [{"type": "text", "text": (
        f"Video title: {meta['title']}\nChannel: {meta.get('channel') or 'unknown'}\n"
        f"Length: {fmt_time(duration)}\n"
        f"Description:\n{(meta.get('description') or '')[:3000]}\n\n"
        f"<section_notes>\n{json.dumps(digest, ensure_ascii=False)}\n</section_notes>\n\n"
        f"Write the overview in {language}. Use the video's real title unless it is clickbait; "
        "then give a clear descriptive title."
    )}], Overview, effort="medium")
    return Notes(overview=overview, sections=sections)
