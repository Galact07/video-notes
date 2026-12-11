# Video Notes

Paste a YouTube link (or upload any video). Get back a well-structured study PDF, and optionally a
PowerPoint deck, so you never have to rewatch a 3-hour lecture to remember what was in it.

**What the PDF contains**

- **Cover:** title, one-line summary, "at a glance" overview, who it's for, key takeaways
- **Contents:** clickable, with page numbers (also in the PDF sidebar)
- **One chapter per topic:**
  - a short summary and key points
  - sub-topics, with the right screenshot placed under each one (slides, diagrams, code, demos; no talking heads)
  - step-by-step instructions, code and commands exactly as shown on screen
  - examples, a "tips & watch-outs" box, and new terms defined
- **Timestamps** that open the video at that exact moment
- **At the end:** action items, resources mentioned, a glossary, and "Test yourself" review questions with answers

## How it works

1. **Get the video:** `yt-dlp` downloads it at 720p. YouTube's own captions are used when they exist (fast). If not, the audio is transcribed with Whisper.
2. **Screenshots:** `ffmpeg` samples frames across the whole video and drops near-duplicates.
3. **Notes:** the video is split into ~25 minute parts. Claude reads each part's transcript and candidate screenshots in parallel, writes structured notes, and picks the screenshots worth keeping. A final pass writes the overview, takeaways, glossary and review questions.
4. **Render:** the notes are laid out as a PDF (ReportLab) and optionally a PPTX (python-pptx).

## Setup

You need Python 3.10+, `ffmpeg`, and an Anthropic API key (https://console.anthropic.com).

```bash
# macOS: brew install ffmpeg   ·   Ubuntu: sudo apt install ffmpeg   ·   Windows: winget install ffmpeg
cd video-notes
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...                     # Windows: set ANTHROPIC_API_KEY=...
```

## Use it

**Website**

```bash
uvicorn app:app --port 8000
```

Open http://localhost:8000, paste a link, then download the PDF when it's ready.

**Command line**

```bash
python cli.py "https://www.youtube.com/watch?v=..." --pptx
python cli.py lecture.mp4 --language Hindi
```

Each run's files (the PDF, PPTX, screenshots and `notes.json`) go in `jobs/<id>/`.

## Settings (environment variables)

| Variable | Default | What it does |
|---|---|---|
| `VIDEO_NOTES_MODEL` | `claude-opus-5-5` | Claude model that writes the notes |
| `WHISPER_MODEL` | `small` | Speech-to-text size when there are no captions (`base` = faster, `medium` = more accurate) |
| `VIDEO_NOTES_DIR` | `./jobs` | Where outputs are stored |

## Good to know

- **Cost:** Claude is billed per use. Most of the cost comes from the screenshots sent for review (up to 36 per 25 minutes). Expect roughly a few US dollars for a 3-hour video on Opus; check your usage page after the first run. To spend less, lower `FRAMES_PER_PART` in `videonotes/notes.py`.
- **Speed:** videos with captions are fastest. Without captions, Whisper on a laptop CPU can take a long time on multi-hour videos. A GPU, or `WHISPER_MODEL=base`, speeds it up.
- **YouTube blocking:** YouTube sometimes blocks downloads, especially from cloud servers. It works best on your own computer. If a video fails, download it yourself and upload the file instead.
- **Private or members-only videos** need yt-dlp cookies (see the yt-dlp docs on `--cookies-from-browser`).
- **Copyright:** only process videos you have the right to download, and use the notes for personal study.

## Also in this repo: the `/edit` reel skill

`skills/edit/` is a separate tool, a [Claude Code](https://claude.com/claude-code) skill that edits your own raw footage
into a vertical Instagram reel in the *style* of a reference reel (never its footage). It shares this repo's toolset:
`yt-dlp`, `ffmpeg` and Whisper.

- **What it does:** it studies the reference (cut speed, beats, text style, colour), times the lyrics and beats from the song, cuts
  your clips on the beats, adds word-by-word or animated title text, grades the footage, and delivers a preview with the song
  plus a no-music copy to post with Instagram's "Use audio".
- **Install:** copy `skills/edit/` to `~/.claude/skills/edit/`, then type `/edit` in Claude Code.
- **Without Remotion:** `skills/edit/tools/textfx.py` adds animated titles with plain ffmpeg and Pillow:

```bash
python skills/edit/tools/textfx.py in.mp4 out.mp4 --text "ARTIST|CITY '26" --sub "ARCHIVED BY you" --look ref --style track
```

See [`skills/edit/README.md`](skills/edit/README.md) for the full workflow and the macOS notes.

## Project layout

```
app.py                 web server (FastAPI) + job queue
cli.py                 command-line entry point
static/index.html      the web page
videonotes/
  source.py            YouTube download / local file, picks the best caption track
  transcript.py        caption parsing, Whisper fallback
  frames.py            screenshot sampling + de-duplication
  notes.py             Claude prompts and the notes schema
  pdf.py               PDF layout
  slides.py            PowerPoint layout
  pipeline.py          runs the steps and reports progress
sample/sample-layout.pdf   layout preview made from placeholder notes
skills/edit/           /edit reel skill (separate from Video Notes)
  SKILL.md             the 5-command process and its rules
  scripts/             ingest, colour match, montage, render, QC
  tools/textfx.py      animated titles for ffmpeg-only edits
```
