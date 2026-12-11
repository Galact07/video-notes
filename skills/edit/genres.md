# Genre playbook - read the matching section during PLAN (step 2)

The reference decides the style. This file decides what a professional checks so the edit fits the GENRE.
MUSIC STRUCTURE FIRST (learned on the first real reel, 2026-10-15): find the song's DROP (biggest bass/energy jump after a
quieter build) before choosing the excerpt - start the reel 3-5 s before the drop, put a building sequence (calm/moody
shots, cuts getting faster, a speed-up shot) before it and the BEST clip ON the drop (1x hit -> real slow-mo snap +
flash + shake + boom). A loud section with no drop (e.g. mid-chorus) gives no hook. Then energy cuts on beats/accents,
calm emotional close. Verify after the build: every cut within half a frame of its beat (measure, correct, rebuild).
Universal: hook in the first 1-1.5 s (`reel.py check` warns if nothing changes before 1.5 s) (strongest visual, not the establishing shot unless it is spectacular);
every cut on a music hit or beat; vary shot scale (wide -> close -> detail); end on a clean, still, satisfying frame
(or a loop back to the first shot); never leave a shot running after its "moment" is over.

## Travel
- Structure: hook (best view / action) -> arrival/movement -> places -> people/food details -> golden-hour payoff -> end/loop.
- Shots 0.4-1.2 s in fast sections, 1.5-3 s on hero views. Speed-ramp moving shots (walking, driving, drone) INTO the cut.
- Transitions that read as "travel": whip pans in the direction of movement, match cuts (same shape/motion across places),
  zoom-blur on beat drops, a few dissolves only in calm/emotional parts. Never mix more than 2-3 transition types.
- Natural sound (`audio` 0.2-0.5) on 1-3 moments: waves, street, plane, a laugh. It makes it feel real, not AI.
- Colour: per-clip LUT is essential (sun/shade/indoor). Check the spread line of colormatch: < ~12 per column.
- Horizontal/drone clips: set cropX on the subject; slow drone shots tolerate a slight extra `zoom` 1.05-1.1.
- Pitfalls: same-location shots back to back, tilted horizons, shaky walking shots without `stab`, too many dissolves.

## Trek / adventure / outdoors
- Story arc: start (gear, trailhead) -> struggle (steep, breath, steps) -> reveal (summit / view) -> payoff (pose, silence, wide).
- Hold the REVEAL longest (2-4 s) with a slow push or speed ramp down to 0.4x; put the biggest music hit on it.
- POV and footsteps shots: always `stab`; keep them short (0.4-0.8 s) - they carry energy, not information.
- Sound: wind/breath/footsteps natural audio under music builds tension before the reveal; flash or whip on the drop.
- Colour: keep sky/greens natural - lower colormatch strength (0.6-0.7) if the reference is a different landscape.

## Food
- Structure: hook = most appetising moment (cheese pull, pour, sizzle, cut-through) -> ingredients/process -> plating -> first bite/reaction.
- Macro/detail shots; slow motion 0.4-0.6x on pours, drips, steam (filmed at 60-120 fps = real frames, automatic); fast 1.5-2x on repetitive prep.
- Sound design matters MORE than in any genre: sizzle, crunch, pour (natural `audio` 0.4-0.8, or sfx); music lower (0.6-0.8).
- Colour: warm, saturated but appetising - check whites (plates) stay white; never let greens go yellow or meat go grey.
- Pitfalls: steam/smoke frames read as "blurry" to the brief - they are fine; shaky handheld macro -> `stab` + zoom 1.1.

## Gym / fitness / physique
- Optional saved look: preset `gym_moody`. Poses held 1.5-2.5 s, cuts on hits, zoom-blur or flash transitions, slow push-ins, dark warm grade.
- Training clips: show the full rep (no cutting mid-rep), slow motion on the hardest rep, speed up rest periods.
- End on a strong still pose; avoid hands near waistband/clothes adjustments at the out point.

## Talking / tutorial reels (tools: captions + pageText, face map, layouts, graphics, b-roll index, review gate)
- Hook line in the first sentence; cut every pause; punch-in every 2-3 sentences; captions with keyword highlights.
- Never put text or graphics over the face; screen recordings need zoom-ins on what is being clicked.
- B-roll from `broll/` over abstract sentences ("I was exhausted" -> late-night typing clip).

## Choosing transitions (ffmpeg xfade names in shots.json; Remotion fx in edit.json)
| feel | use |
|---|---|
| energy, beat drop | Remotion `zoomBlurOut/In`, `flash`, `whipOut/In` (dir = movement direction) |
| movement / travel | `whip`, xfade `slideleft` / `smoothleft`, speed ramp into a hard cut |
| calm / emotional | `dissolve:0.4-0.6`, xfade `fadeblack` (end of a chapter) |
| playful | xfade `circleopen`, `radial`, `zoomin` (sparingly) |
| documentary / clean | hard cut on the beat - the default |
