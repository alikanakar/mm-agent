---
name: craft-edit
description: How a piece is changed after it exists - new material after the change point, earlier beats keeping their frames, retired files kept, versions never overwritten, and only the changed beats rendered.
---

# Craft: edit

An edit is a change to a piece the human has already seen. The aim is to touch as little as possible and to be able to say exactly what changed.

## Where the change goes
- New material goes after the change point. Everything before it keeps its words, its sound and its frames.
- When a paragraph is re-recorded, cue the first new beat at the first word of that paragraph. Every earlier beat then keeps its window, and the fix path reuses it.
- A change to timing, a speech file or the plan object moves every frame after it. Beats before it do not move. The render tool compares each beat's window with the version before; a beat whose window is unchanged is reused, the rest are drawn.
- A renamed key or an added key is not a timing change. Only a moved cue is.
- A re-record changes the clock. Run the fit check again before rendering: a clip that fitted the old window may not fit the new one.

## What moves with the facts
- When the facts move, three things move with them: the "as of" line, the credits and their sources, and the script's hedges. Check all three before the voice is recorded.
- A fact that can still change is re-checked right before the voice is recorded, not when the plan was written.

## Files
- A retired speech file moves to a dated folder under the audio folder, with a line saying why. Never overwrite it: the version the human heard must stay reproducible.
- The plan moves with the piece: a new plan version carries the new script, the new shot rows and the new acceptance criteria. The frozen plan is never edited.
- The shot table is updated before the render. A swapped clip or still is named there, or the credits miss it.

## Rendering the change
- Name the beats the change touches and the version to reuse from. Say in the reply and the log what was rendered and what was reused.
- The reused picture is byte-identical to the version before. If a reused beat looks different, the change reached further than named: render everything.
- A version the human never saw can be removed and its number reused, with a line in the log. A version the human saw stays as it is.
- After the render: report, stop. The next change is the next go.
