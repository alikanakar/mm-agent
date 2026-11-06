---
name: craft-image
description: How stills come into a piece - archive first, the original file for the frame and the working copy for looking, resolution checked before a full-frame role, no people, logos or screens, always a camera move.
---

# Craft: image

A still is a picture the camera moves over. It can come from the archive, from generation, or from a render of the composition itself.

## Finding one
- Archive first for anything that should look real; generation only when the archive has nothing. Stylised pictures are generated.
- Short queries find more than long ones. Retry with fewer words before concluding the archive has nothing.
- The licence rule is the brand's: public domain and CC0 by default, credited licences only when the brief allows, and then every credited file goes on the credits card from its sidecar.
- Who or what is in the picture is a separate question from its licence; the people-and-marks rule has three tiers. A public figure's photo needs a line in the plan, a caption, and a beat that is about that person: a face beside a claim that is not about them is the real risk, not the face itself. Private people and faces in stock clips are never used. A company's mark may say which company is meant, and never sits on a recreation. Look at the picture before it is used, not at its title; the archive tool reports a restriction notice when Commons carries one.

## Size
- Check the size you can actually download before giving a still a full-frame role. A camera move on a still needs more pixels than the frame: a push or a pan shows the edges of a picture that only just fits.
- The working copy is for looking. The composition gets the original file. Enlarging a working copy to the frame goes soft.
- A generated still is looked at, then trimmed if it carries borders.

## In the frame
- A still always moves: a pan, a push or a drift. The move is slow enough to read as a camera, not a slide.
- A still can sit behind a drawn device as its backdrop; a gradient or vignette keeps the device readable.
- Pictures of events are checked against the dates of the events.

## Generated pictures
- Generated stills follow the same tiers. Invented people are fine; a real, identifiable person, a real mark or a real product is never generated.
- A realistic generated picture of a real place or event is marked as generated in the credits, and the platform's synthetic-content disclosure is set when posting. Stylised work needs neither.
- Generated pictures are looked at the same way: borders trimmed, text in the picture read (it is usually wrong), hands and signs checked.

## Operators
- A cutout (background removal) works on a subject with a clean edge against a plain background; generate the picture that way when a cutout is the goal. Look at the edge at full size: hair, glass and thin parts are where it fails. The local engine is free; the paid one is for when the local edge is not good enough.
- Order of operations: generate, trim, cut out, then upscale last, so every step before it works on the smaller file. The paid cutout and the paid background generator keep the input's size when they are given the picture's public URL, and return about 1000 px wide for a local file; give an archive picture by its source URL, and upscale a local one after.
- A generated background can add objects next to the subject. Look at it before it is used; a seed makes a good one repeatable.
