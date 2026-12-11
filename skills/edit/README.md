# /edit: Claude Code skill for reference-style Instagram reels

Turns your own raw footage into a finished vertical reel that matches the *style* (never the footage) of a reference reel.

## Install
Copy this folder to `~/.claude/skills/edit/`, then type `/edit` in Claude Code.

## Contents
- `SKILL.md`: the 5-command process (`reel.py new / brief / build / check / final`) and its rules
- `scripts/`: the ingest, colour match, montage, render, QC and safety scripts
- `genres.md`, `review_rubric.md`: genre notes and the independent-review rubric
- `tools/textfx.py`: animated titles for ffmpeg-only edits (no Remotion), with the styles `pop | rise | type | track` and `--look ref` (a heavy wide title in a left-aligned block plus a credit line)

## Workflow for aesthetic concert reels
1. Inputs: an Instagram reference reel link, the YouTube link of its song, and your raw clips.
2. Study the reference (cuts, beats, text style, grade), then list what to keep and what to improve.
3. Take the lyric words and beats from the **song**, not from the raw video audio.
4. Cut on the beats so the shots read as one continuous story. Drop any shot that feels unrelated.
5. Add word-by-word text (script font for the key words, small bold for the rest), a grade and grain.
6. Deliver a preview with the song, plus a no-music copy to post with Instagram "Use audio".

## macOS notes
- If ffmpeg has no `zscale`, convert iPhone HLG HDR with `avconvert -p Preset3840x2160` first (it outputs 30 fps).
- Fonts used: Avenir Next Heavy, Snell Roundhand.
- The full Remotion engine expects `~/Documents/Reel Studio/editor`, which is not included here. The face-map step is Windows-only (`face_detect.ps1`).

## Example
```bash
python tools/textfx.py in.mp4 out.mp4 --text "THE WEEKND|MUMBAI '26" --sub "ARCHIVED BY you" --look ref --style track
```
