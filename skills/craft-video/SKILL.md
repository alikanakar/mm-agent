---
name: craft-video
description: How archive clips come into a piece - a frame looked at before use, length checked against the beat, a start offset instead of a loop, signage and screens treated as logos, every clip inside its own sequence.
---

# Craft: video

An archive clip gives a beat a place. It is footage, not the point, so it has to behave: long enough, clean, and in its own sequence.

## Choosing a clip
- Look at a frame of the clip before it becomes a backdrop. Titles lie; a frame does not. Signage, storefronts and products that happen to be in the frame are fine; prominence is the test, a sign that becomes the point of the frame is not incidental any more. Faces of private people are never used. Dark footage hides all of this until the render, so look at a bright frame.
- The clip must be at least as long as the window it sits under, counted from its start offset. A clip that runs out becomes a frozen frame. The window is known only once the clock exists, so the fit is checked then, not at plan time, and again after any re-record. A clip used in two beats starts where each beat wants it; nothing is owed between the two uses unless the row says the second continues the first.
- Resolution: check the size you can download before giving a clip a full-frame role. A small clip behind a device, with a vignette, is fine; a small clip alone on the frame is not.
- Converting a clip to another codec does not speed up the render. Do not add a conversion step.

## In the frame
- Every clip sits inside a sequence that starts where the clip starts. Otherwise its clock runs from the film's start and a short clip freezes on its last frame.
- Full-bleed behind the drawn elements, with a small parallax from the camera and a vignette, reads as place. A clip framed inside a drawn element reads as a television.
- The clip goes through the renderer's own video component, which waits for the file before a frame is captured.

## Records
- Every clip has a sidecar and a line in the sources file. The credits card is built from the sidecars of credited files.
- The shot table names the clip by its file. A swap is complete only when the shot table says the new name.

## Generated clips
- Generated clips follow the people-and-marks tiers: invented people are fine, a real person, mark or product is never generated. A realistic clip of a real place or event is marked as generated in the credits and disclosed on the platform; stylised work is not.
- An upscaled clip comes back from the model as 10-bit HEVC, which the composition cannot play; the tool writes the 8-bit H.264 copy to use and keeps the original beside it. Cut the clip to the beat before upscaling or cutting out: both are priced by the second.
- The paid video cutout is a last resort, not production quality: soft hair, halos on bright backdrops, fringes where the motion blur was. Use it for a background element or a filler, never a hero shot; for a clean edge, shoot or generate against a plain background instead.
- A cutout clip with transparency needs a container that carries alpha (VP9 webm, ProRes mov). The browser plays VP9 alpha as is; ffmpeg's default VP9 decoder drops it, so any ffmpeg step on such a clip decodes with libvpx-vp9 or the cut silently disappears. The paid cutout takes a local clip or an archive clip's source URL.
- The exact first and last frames of a clip come from the frame tool; video models that continue a shot start from them.
- Generated clips are short and loop badly. Treat them as a still with motion: one beat, one use, a camera move over them, never a backdrop for a long beat.
