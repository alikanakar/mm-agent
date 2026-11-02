---
name: craft-render
description: How a piece is rendered and re-rendered - full size, split at beats across several processes, sound built once from the plan, versions never overwritten, a fix re-rendering only the beats it touches.
---

# Craft: render

The render tool does the mechanics. This skill is the handful of habits that make its results exact and its speed real.

## How a render works
- The scene is bundled once. The piece is split at beat boundaries. Several processes draw the beats at the same time, one segment file per beat, as many processes as the machine says it can carry. The soundtrack is built once from the plan file by ffmpeg while the picture draws. Segments are joined without re-encoding and the sound is laid under. The result is the next `vN`.
- A smaller picture is not faster. The time goes into drawing each frame, not into pixels. There is no proxy; if someone needs a small file, make it from the render with ffmpeg.

## Habits that keep segments exact
- **Every frame from its frame number alone.** No component may remember the last frame. State carried across frames draws differently when a segment starts in the middle.
- **Sound lives in the plan file only.** The composition's own audio tags are not what is heard. A sound that is not in the plan is missing.
- **Quality-based encoding, never a fixed bitrate**, so a cut between segments does not show.
- **Beat windows come from the shot table's cue words.** A beat is what the human can name; keep the shot table current and the tool can speak in beats. A beat shorter than about a second shares a segment with the beat before it; its name still works.
- **Pictures go through the renderer's own image and video components**, which wait for the file before a frame is captured. A plain browser tag can be captured half-loaded, and a segment that starts on that frame will show it.

## Re-rendering after a fix
- Name the beats the fix touches. The tool renders them and the beat after each, which carries the fade, and takes the rest from the version before.
- The tool warns, it does not refuse. A warning that timing or the sound plan changed means every later frame moved: render everything. A warning that other shared files changed means the agent decides whether the reused beats depend on them. In doubt, render everything; it is minutes.
- Say in the reply and the log what was rendered and what was reused.

## What the human sees
- Always the whole stitched piece, never a clip of the changed beat.
- Every version the human has seen stays as it is. A change is the next version.
- After a render: report the result and the checks, then stop. Another render needs another go.
