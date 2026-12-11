# Reel Editor + Video Notes

This repo holds two tools that share one toolset (`yt-dlp`, `ffmpeg`, Whisper and Claude):

1. **[Reel Editor (`/edit`)](#reel-editor-edit):** turns your own raw footage into a finished vertical Instagram reel in the *style* of a reference reel. This is the main tool, documented in depth below.
2. **[Video Notes](#video-notes):** turns a YouTube video or lecture into a study PDF and slide deck (at the end of this page).

---

## Reel Editor (`/edit`)

A [Claude Code](https://claude.com/claude-code) skill that works like a professional short-form editor. You give it:

- a **reference reel** (an Instagram, TikTok or YouTube link) whose *style* you want,
- the **song** used in it (YouTube link), and
- your **raw clips and photos** (phone footage of a concert, a trip, an event).

It returns a finished 9:16 reel that matches the reference's pacing, text, colour and energy, using **only your footage**. It never reuses the reference's video.

### What it can do

| Area | What happens |
|---|---|
| **Style reading** | Downloads the reference and measures its cut times, shot lengths, text style and fonts, grade (contrast, saturation, warmth), transitions and ending, then writes a `STYLE_CARD.md` with the positives to copy and the weak spots to improve. |
| **Footage analysis** | Reads every clip: length, fps (60/120/240 fps clips are used for real slow motion), HDR, shakiness, exposure, and the best moments. Builds a contact sheet so the shots can be picked by eye. |
| **Music-first cutting** | Finds the song's **drop**, starts the reel 3–5 s before it, builds tension with calmer shots and faster cuts, and lands the best clip *on* the drop. Every cut is placed on a beat (within half a frame) and checked after the build. |
| **Lyrics on screen** | Times each lyric word from the **song** with Whisper and shows them word by word: a script font for the key words, small bold for the filler, centred and inside Instagram's safe zones. |
| **Animated titles** | Title cards in four motion styles (`pop`, `rise`, `type`, `track`), plus a `ref` look: a heavy, wide, left-aligned title with a small credit line. |
| **Colour** | Matches every clip to the reference's look (an automatic LUT per clip), then a moody grade: crushed blacks, rich stage colours, vignette and film grain. iPhone HDR (HLG and Dolby Vision) is tone-mapped automatically. |
| **Motion** | Speed ramps, real slow motion from high-fps clips, stabilisation for shaky shots, punch-in zooms, and transitions (`dissolve`, whip, zoom-blur, flash) only on hard cuts. |
| **Audio** | Your recorded sound stays real and is never replaced by a synthetic voice. Music is ducked under speech, and the mix is levelled to −14 LUFS with true peak ≤ −1 dBTP. |
| **Quality gate** | Every export runs through `qc.py`: resolution, fps, codec, colour tags, A/V length, loudness, and black, frozen or silent stretches. A strict reviewer rubric scores 10 categories, and the reel ships only when every score is 9 or higher. |
| **Delivery** | A preview **with** the song, a **no-music** copy (you post with Instagram's "Use audio" so the real track is attached), a cover image, and `DELIVERY.md`. |

### The 5-command process

The skill drives one script, `scripts/reel.py`:

| # | Command | What it does | Then |
|---|---|---|---|
| 1 | `reel.py new <job> --type montage --ref <video> --clips <folder> [--music reference]` | Reads the reference style and analyses your footage in parallel, writing `STYLE_CARD.md` and a footage report | Claude fills in the card's **Decisions** and reads the genre playbook |
| 2 | Write `shots.json`, then `reel.py brief <job>` | `brief.jpg` with IN / MID / OUT / AFTER frames for every shot, plus warnings | You approve the plan, or just say "go" |
| 3 | `reel.py build <job>` | Colour match per clip, cutting, and a face map for talking-head reels | Claude writes the creative plan (`edit.json`): captions, zooms, fx, music |
| 4 | `reel.py check <job>` | Key-moment stills, safety warnings, a hook check and reviewer advice, all without rendering the video | Fix and re-check until every score is 9 or higher |
| 5 | `reel.py final <job>` | Split render, loudness, the **QC gate**, the no-music copy, the cover and `DELIVERY.md` | QC must say PASS |

Resume any job later with `python scripts/reel.py status <job>`.

#### `shots.json` (one entry per shot)

```json
{"clip": "IMG_0412.MOV", "in": 3.20, "out": 4.05, "speed": 1.0, "stab": true,
 "cropX": 0.5, "zoom": 1.08, "audio": 0.4, "transition": "xfade:zoomin:0.3"}
```

Fields: `ramp` (speed ramp), `freeze`, `cropX/cropY` (reframe horizontal clips to 9:16), `transition` *into* the shot (`cut`, `dissolve:0.4`, `xfade:<slideleft|circleopen|radial|zoomin|fadeblack|hblur…>:0.3`). Clips shot at 60 fps or faster give real slow motion. 30 fps clips below 0.7× fall back to optical flow.

#### `edit.json` (the creative layer)

`captions` (font, size, colour, highlight colour, animation `pop | word-pop | fade | slide`), `zooms` (`snap | smooth | linear`), `fx` (`zoomBlurIn/Out`, `whipIn/Out`, `flash`, `focusIn`), `texts`, `cards`, `images`, `sfx` (whoosh, swish, pop, boom, riser…), `music` (volume, duck, fades, offset), `grade` (vignette, grain, letterbox, small trims).

### Workflow for aesthetic concert reels

1. **Send** the Instagram reference link, the YouTube link of its song, and your raw clips.
2. **Read the reference:** list what to keep (pacing, fonts, grade) and what to improve.
3. **Time the song:** take the lyric words and beats from the song itself, never from the noisy concert audio.
4. **Pick shots that tell one story** (arrival → crowd → artist → the drop → a calm ending), and drop anything that feels out of place.
5. **Cut on the beats,** add word-by-word lyrics, and grade.
6. **Check stills** frame by frame, fix anything under 9/10, then deliver both files.

**Shooting tips for the best result:** film in 4K at **60 fps**, hold each shot for 3 seconds or more, get close-ups (faces in the stage light, hands, phone lights, silhouettes), and film the drop of your favourite song steady for 10–15 s.

### Light mode: ffmpeg only (no Remotion)

The full engine renders captions with Remotion. Without it, `tools/textfx.py` gives animated text using just ffmpeg and Pillow:

```bash
# title card in the reference style
python skills/edit/tools/textfx.py in.mp4 out.mp4 --text "ARTIST|CITY '26" --sub "ARCHIVED BY you" --look ref --style track

# other motion styles: pop | rise | type | track
python skills/edit/tools/textfx.py in.mp4 out.mp4 --text "TIME TO GO" --style pop --start 0.3 --dur 3
```

| Option | Meaning |
|---|---|
| `--text` | Title lines, separated by a vertical bar (`\|`) |
| `--sub` | Small credit line |
| `--style` | `pop` (bounce in), `rise` (slide up and un-blur), `type` (letter by letter), `track` (wide letter-spacing that closes in) |
| `--look ref` | Avenir Next Heavy, left-aligned block, large, faint shadow, credit near the bottom |
| `--start` / `--dur` | When the title appears and how long it stays, in seconds |
| `--y` / `--size` / `--font` | Vertical position, size as a share of the frame width, and font (`Futura`, `Avenir`, `Impact`) |

### Install

```bash
# 1. the skill
cp -r skills/edit ~/.claude/skills/edit
# 2. tools
brew install ffmpeg node           # macOS
pip install faster-whisper pillow numpy yt-dlp
```

Then type `/edit` in Claude Code with your reference, song and clips.

The full render engine also needs the Remotion editor at `~/Documents/Reel Studio/editor`, which isn't included here. Light mode works without it.

### macOS notes

- If your ffmpeg has no `zscale` filter, convert iPhone HLG HDR first with `avconvert -s in.MOV -p Preset3840x2160 -o out.mov` (the output is 30 fps).
- Fonts used: Avenir Next Heavy (titles), Snell Roundhand (script lyrics), Futura.
- The face-map step (`face_detect.ps1`) is Windows-only, so talking-head reels need a Mac replacement. Montages don't use it.

### Rules the editor always follows

- It copies the reference's style and never its footage.
- Your recorded sound is the voice: never synthetic, and never muted unless you ask.
- It never renders the whole video just to look; it checks stills.
- Text stays out of Instagram's UI zones (bottom ~20%, top ~10%, right edge) and off faces.
- It's honest about limits: the edit score is reported separately from the "footage ceiling".

### Layout

```
skills/edit/
  SKILL.md             the 5-command process and its rules (what Claude follows)
  genres.md            genre playbook: music-first structure, hooks, endings
  review_rubric.md     10-category reviewer rubric (all scores must be 9 or higher)
  scripts/
    reel.py            the 5 commands (new / brief / build / check / final / status)
    ingest.py          footage analysis (fps, HDR, shake, exposure)
    style_card.py      reference style reading
    shots.py, brief.py shot plan + brief image
    colormatch.py      per-clip LUT colour match
    montage.py         cutting, speed ramps, stabilisation, transitions
    prepare.py         talking-head trimming (pauses, retakes)
    hdr.py             HLG / PQ to SDR tone mapping
    split.py, render.py  final render (ffmpeg footage + Remotion overlay)
    qc.py, safety.py   QC gate and safe-zone / face checks
    shootbrief.py      shoot brief from a reference
    preset.py          optional saved looks
  tools/textfx.py      ffmpeg-only animated titles
```

---

## Video Notes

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

### How it works

1. **Get the video:** `yt-dlp` downloads it at 720p. YouTube's own captions are used when they exist (fast). If not, the audio is transcribed with Whisper.
2. **Screenshots:** `ffmpeg` samples frames across the whole video and drops near-duplicates.
3. **Notes:** the video is split into ~25 minute parts. Claude reads each part's transcript and candidate screenshots in parallel, writes structured notes, and picks the screenshots worth keeping. A final pass writes the overview, takeaways, glossary and review questions.
4. **Render:** the notes are laid out as a PDF (ReportLab) and optionally a PPTX (python-pptx).

### Setup

You need Python 3.10+, `ffmpeg`, and an Anthropic API key (https://console.anthropic.com).

```bash
# macOS: brew install ffmpeg   ·   Ubuntu: sudo apt install ffmpeg   ·   Windows: winget install ffmpeg
cd video-notes
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...                     # Windows: set ANTHROPIC_API_KEY=...
```

### Use it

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

### Settings (environment variables)

| Variable | Default | What it does |
|---|---|---|
| `VIDEO_NOTES_MODEL` | `claude-opus-5-5` | Claude model that writes the notes |
| `WHISPER_MODEL` | `small` | Speech-to-text size when there are no captions (`base` = faster, `medium` = more accurate) |
| `VIDEO_NOTES_DIR` | `./jobs` | Where outputs are stored |

### Good to know

- **Cost:** Claude is billed per use. Most of the cost comes from the screenshots sent for review (up to 36 per 25 minutes). Expect roughly a few US dollars for a 3-hour video on Opus; check your usage page after the first run. To spend less, lower `FRAMES_PER_PART` in `videonotes/notes.py`.
- **Speed:** videos with captions are fastest. Without captions, Whisper on a laptop CPU can take a long time on multi-hour videos. A GPU, or `WHISPER_MODEL=base`, speeds it up.
- **YouTube blocking:** YouTube sometimes blocks downloads, especially from cloud servers. It works best on your own computer. If a video fails, download it yourself and upload the file instead.
- **Private or members-only videos** need yt-dlp cookies (see the yt-dlp docs on `--cookies-from-browser`).
- **Copyright:** only process videos you have the right to download, and use the notes for personal study.

### Project layout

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
```
