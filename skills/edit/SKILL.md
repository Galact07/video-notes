---
name: edit
description: Edit the user's raw footage into a finished Instagram reel in the style of a reference reel - standard 5-command process (reel.py new/brief/build/check/final): parallel style read + footage analysis, edit brief, auto colour-match, cut, effects, captions, music, stills check, split render, QC gate, deliverables. Use when the user says /edit, gives a reference + their own clip(s), or wants a shoot brief for a style.
---

# /edit - the standard process

Root: `~/Documents/Reel Studio`. Scripts: `$HOME/.claude/skills/edit/scripts/` (below `$S`). Engine: Remotion in `editor/` + FFmpeg.
Every reel has a NEW reference (style, never a copy). Saved presets (`preset.py`) are optional, only when the user reuses a look.

## Hard rules
- AUDIO: the user's own recorded audio is ALWAYS the voice. Never generate/add a synthetic (TTS) voice in a real job. Never mute
  speech or meaningful sound unless asked - duck the music under it.
- Never reuse the reference's footage. Reference music -> deliver a no-music copy (post with Instagram "Use audio") - `--music reference`.
- Never render the video just to look - use `reel.py check` stills.
- TOKEN BUDGET: read only what the commands print (each <= ~30 lines). Images per job: STYLE_LOOK + STYLE_TRANSITIONS, the footage
  sheet(s), brief.jpg (montage), 1-2 keymoments grids per check, the final review grid. Open single frames only to settle a doubt.
- Resume any job in a new chat: `python $S/reel.py status <job>`.

## The 5 commands
| # | command | what it does | then Claude / user |
|---|---|---|---|
| 1 | `reel.py new <job> --type montage\|talking --ref <video or references/<name>> --clips <folder or video> [--genre ...] [--music reference\|own\|none] [--ref-speech]` | /watch --quick on the reference + footage analysis IN PARALLEL -> `STYLE_CARD.md` (+2 images), footage report | look at the 2 style images + footage sheet; fill the card's **Decisions**; read the genre section of `genres.md` |
| 2 | montage: write `raw/<job>/shots.json`, then `reel.py brief <job>` | brief.jpg (IN/MID/OUT/AFTER per shot) + warnings; cut times default to the reference's | **user approves** the brief (image + 5-line summary) - or said "go" |
| 3 | `reel.py build <job> [--strength 0.85] [--prepare "--max-pause 0.25 --drop a-b"]` | colour match (per clip) + cut (`montage.py` / `prepare.py`) + face map (talking) | write the creative plan into `editor/public/jobs/<job>/edit.json` |
| 4 | `reel.py check <job>` | key-moment stills, SAFETY warnings, hook check, reviewer advice | fix -> re-check until every score >= 9 |
| 5 | `reel.py final <job> [--cover 0.6]` | split render + loudness + **QC gate** + no-music copy + cover + `DELIVERY.md` | show the user; QC must say PASS |

Typical machine time: new 1-2 min, build 1-2 min, check ~1 min, final ~1-3 min (15 s reel).

## shots.json (montage) - format in `shots.py` docstring
Per shot: clip/in/out, `speed` or `ramp`, `stab` (always when ingest says shaky), `cropX/cropY` (horizontal clips), `zoom`,
`audio` (natural sound 0.2-0.8), `freeze`, `transition` INTO the shot (`cut` | `dissolve:0.4` | `xfade:<slideleft|smoothleft|wipeleft|
circleopen|radial|zoomin|fadeblack|hblur...>:0.3`). Plan cuts on the reference's cut times / strong hits (STYLE_CARD).
Slow motion: clips filmed at 60/120/240 fps use REAL frames automatically (ingest flags them); 30 fps clips below 0.7x fall back to
optical flow (slow, can wobble) - prefer high-fps clips for slow shots; `smooth: false` forces frame-hold.

## edit.json creative fields
| field | notes |
|---|---|
| `pageText` | caption lines written by YOU (natural phrases, no weak line endings) - render fails loudly if they don't match the words |
| `words[i].hl` | keyword highlights (1 per 1-2 lines) |
| `captions` | font (Montserrat, Poppins, Inter, Anton, Bebas Neue, Oswald, Archivo Black, Plus Jakarta Sans, DM Sans, Bangers, or any Google font), weight, size, color, activeColor, highlightColor, stroke*, box, y 0.55-0.75, uppercase, maxWords, maxChars, animation (pop/word-pop/fade/slide). Lines auto-fit to one line. |
| `zooms` | `{start,end,from,to,ease: snap\|smooth\|linear,x,y}` (done by FFmpeg in the final - sub-pixel, fast) |
| `fx` | `{t,type: zoomBlurOut\|zoomBlurIn\|focusIn\|flash\|whipOut\|whipIn, dur, amount, blur, dir}` on HARD cuts only |
| `cards`, `texts`, `images` | card shrink, text pop-ups, overlays |
| `sfx` | `editor/public/sfx/`: whoosh swish pop click boom riser ding blip |
| `music` | `{src,volume,duckTo,fadeIn,fadeOut,offset}` |
| `grade` | colour comes from the LUT; `vignette`, `grain`, `letterbox {size: 0.07}`; brightness/contrast/saturate/warmth = small trims (baked by FFmpeg) |

## Talking / tutorial extras
- `build` runs the face map (Windows face detector). render/check then keep captions off the face (incl. zooms, split panel,
  bubble, faces in b-roll), aim punch-ins at the face, add a dark pill behind captions over busy media, print SAFETY warnings - fix all.
- `layouts`: `split` {src, side: speaker top|bottom, ratio}, `pip` {src, corner, size, shape}, `screen` {src, zooms:[{t,x,y,scale,dur}], corner}.
  `graphics`: `lowerThird`, `list` {title, items, reveal}, `callout` {x,y,w,title}, `progress`, `counter` {from,to,prefix,suffix,dur<=0.4}.
  `broll`: [{start,end,src,from,transition,push}] - media outside editor/public is imported (HDR-safe, 9:16, colour-matched).
- B-roll library: `python $S/broll_index.py` after the user adds clips; `--describe "<id>=<what>"`; pick from `broll/INDEX.md`.
- Rules: no counter/graphic repeating the caption's words; same kind of highlight on parallel lines; end graphics stay visible; >= 64 px margins.

## Independent review gate (only when `check` says REQUIRED: talking reels with layouts/graphics/b-roll, or a self-score < 9)
`check` writes `check_N/REVIEW_PACK.md`. Spawn once on the near-final check: Agent(subagent_type="general-purpose", model="sonnet",
prompt="You are an independent senior short-form video editor... Read <REVIEW_PACK.md>, follow the rubric it points to, view every
listed image, be strict, reply only with the rubric JSON."). Verify each finding on the stills yourself (reviewers misread), fix real ones.

## Scorecard (edits/<job>/score.md)
1 Hook - 2 Cuts (no dead air, no mid-gesture, on hits) - 3 Caption sync - 4 Caption phrasing/readability/safe zone - 5 Style match
(measured vs STYLE_CARD) - 6 Motion quality - 7 Audio (-14 LUFS, voice clear, music under voice) - 8 Look (natural skin) - 9 Story &
ending - 10 Polish. Separate "edit score" from "footage ceiling" honestly.

## Engine facts (measured, keep)
- Final render = SPLIT engine (`split.py`): FFmpeg footage (grade, zooms, grain) + Remotion overlay PNGs (captions/graphics) + Remotion
  audio WAV, composited in 10-bit 4:4:4, encoded once: H.264 High, BT.709 limited range, tagged (phones/Instagram decode it right).
  Frames FFmpeg can't reproduce (cards, layouts, b-roll, zoom-blur/whip/focus fx) are drawn fully by Remotion (`fullFrames`), same
  colour - no seam. Fallback: `render.py <job> --engine remotion`. Colour-fidelity test: `scripts/tests/colortest.py`.
- QC gate (`qc.py`) on every export: size/fps/codec/colour tags, length, A/V length, loudness +-1 LU, true peak <= -1 dBTP, black/frozen/silence warnings.
- Voice clean-up is automatic: noise reduction only as strong as the measured room noise (`--denoise 0` = off).
- iPhone HDR (HLG / Dolby Vision) and HDR10 are tone-mapped automatically (`hdr.py`, mobius) everywhere.
- Intermediates: H.264 yuv420p BT.709 tagged, no B-frames (`-bf 0`, Remotion frame lookup). Phone VFR: always use measured `cuts`.
- `tools/run.mjs` caches the bundle (rebuilds only when `editor/src` changes - first render after a change is ~30 s slower).
