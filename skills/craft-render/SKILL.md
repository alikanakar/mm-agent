---
name: craft-render
description: How a piece is rendered and re-rendered - full size, split at beats across several processes, sound built once from the plan, versions never overwritten, a fix re-rendering only the beats it touches.
---

# Craft: render

The render tool does the mechanics. This skill is the handful of habits that make its results exact and its speed real.

## How a render works
- The composition is bundled once. The piece is split at beat boundaries. Several processes draw the beats at the same time, one segment file per beat, as many processes as the machine says it can carry. The soundtrack is built once from the plan file by ffmpeg while the picture draws. Segments are joined without re-encoding and the sound is laid under. The result is the next `vN`.
- A smaller picture is not faster. The time goes into drawing each frame, not into pixels. There is no proxy; if someone needs a small file, make it from the render with ffmpeg.

## What the composition must give the tool
- The habits that keep a segment exact (frames from the frame number alone, pictures through the renderer's own components, sound only in the plan file, unique cue keys) are the compose craft's. A render only shows whether they were kept.
- Beat windows come from the shot table's cue words. A beat is what the human can name; keep the shot table current and the tool can speak in beats. A beat shorter than about a second shares a segment with the beat before it; its name still works.
- The composition's entry file is in the plan header (`scene:`). The tool reads it when a call names none, so a piece built somewhere other than the default folder renders without anyone remembering to say so.

## Re-rendering after a fix
- Name the beats the fix touches and the version to reuse from. The tool renders them and the beat after each, which carries the fade.
- Every other beat is reused only when its frame window is the same as in that version. A beat whose window moved, or is new, is drawn. So a change after a point costs only the beats after it; a renamed key costs nothing.
- The tool notes other composition files that changed since that version. It does not refuse. The agent decides whether a reused beat depends on them; in doubt, render everything, it is minutes.
- The reused picture is byte-identical to the version before. Say in the reply and the log what was rendered and what was reused.

## What the human sees
- Always the whole stitched piece, never a clip of the changed beat.
- Every version the human has seen stays as it is. A change is the next version.
- After a render: report the result and the checks, then stop. Another render needs another go.
