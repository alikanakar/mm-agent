---
name: craft-compose
description: How a composition is built from a plan - frames that depend on the frame number alone, pictures and clips through the renderer's own components, sound only in the plan file, one plan object with unique keys, and the habits that keep every beat alive and every segment exact.
---

# Craft: compose

Composing is turning the shot list into a composition the renderer can draw. The words are the workflow's: a scene is a stretch of the story and holds beats; a beat is one shot row, one device, one window; a cut is one edit point and can also happen inside a beat. The renderer draws beats in parallel and reuses beats across versions, so the composition has to be exact: the same frame number must give the same picture, every time, from any starting point.

## Rules that keep a segment exact
- **Every frame from its frame number alone.** No component may remember the previous frame or count anything up over time. A segment can start on any frame; what it draws there must not depend on what came before.
- **Pictures and clips go through the renderer's own image and video components.** They tell the renderer when the file is ready, and a frame is captured only then. A plain browser tag gives no signal; a segment that starts on that frame can show a half-loaded picture.
- **Every clip sits inside a sequence that starts where the clip starts.** Outside one, the clip's clock runs from the start of the film: a clip shorter than its own start time shows its last frame, frozen. A frozen run inside a footage beat is this bug until proven otherwise.
- **Sound lives in the plan file only.** The composition's audio tags are not what is heard. A sound that is not in the plan is missing. A looped sound takes its volume as a number computed from the frame, never as a callback: a loop hands the callback its loop frame, not the film's.
- **Encoding is quality based, never a fixed bitrate**, so the joins between segments do not show.

## The plan object
- One object holds every cue: the frame where each named moment starts, read from the spoken words. The composition and the sound plan both read it, so the two agree by construction.
- **Keys are unique across the whole object.** A key written twice silently takes the later value and the earlier beat follows it. After adding a batch of keys, search for duplicates before rendering.
- The plan module turns the clock into windows: a voice beat from its words, a governed beat from what governs it. Beat windows come from the shot table's cue words. A beat is what the human can name. Keep the shot table current: it decides the windows, the credits and what the fix path can address.
- A cue names the spoken word it waits for and which occurrence. A cue that misses is logged by the renderer; read the log after every render and leave no miss.

## Habits that keep a beat alive
- **The first element of a beat arrives with the beat**, not with its cue word. A beat whose first element waits several seconds for a cue leaves an empty frame.
- **Something always moves.** A held graphic reads as a frozen frame. Give every held element a slow drift, let the backdrop move a little, or put footage behind it. Text is never the only motion.
- **A still always carries a camera move.** A pan, a push or a drift, never a static picture.
- **Footage must be at least as long as the window it sits under**, or it becomes a frozen frame, and a live card on top hides the freeze from the measurements. The window is known only once the clock exists; check the fit then, with the variety tool, and again after any re-record. Pick a longer clip, start it earlier, or use less of it.
- **A beat is one device plus its backdrop.** A still, a clip and a drawn device all count as elements and can stack in one beat, but no two neighbouring beats use the same device.
- **When a new group arrives, the previous group exits at the same cue.** Otherwise the frame fills up. Write each exit against the next movement's first cue.
- Motion that only touches a small element barely registers on a dark frame. Motion that touches the whole frame does: a camera drift, a moving backdrop, footage behind.

## Files the composition uses
- Pass the original file to the composition, never the working copy. A working copy is for looking; enlarged to the frame it goes soft.
- Name assets in the shot table by their file. The credits are built from those names; a swap is complete only when the shot table names the new file.
- Items import shared code from the library; they never paste it. Forking a kit into the item is allowed.

## Before the first render
- Render stills of key moments and look at them. Then a contact sheet of the whole piece, one frame every few seconds with a timestamp, read before any long render.
- Check the shot table as data with the variety tool: devices repeated, beats cluttered, footage used past its length.
- Diagnose a visual problem from a frame range, never from one grabbed frame.
