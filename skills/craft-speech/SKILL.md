---
name: craft-speech
description: How narration is made - the voice from the plan's contract, one call per paragraph with its neighbours for continuity, estimate before spend, word timings kept beside the audio, retired takes kept.
---

# Craft: speech

Speech is paid and it drives every timing in the piece. Two habits matter most: the right voice, every time, and knowing the cost before the call.

## Speech as the clock
- In a narrated piece the voice is the clock: it is made first, it does not move afterwards, and every picture fits to it. When the plan names another clock (a track, a length), the words carry a budget, are cut to it before Gate 1, and speech is checked against its window like any other timed element.

## The voice
- The voice is the one the human approved at Gate 1, written in the plan header. The speech tool reads it when a call names none. Never rely on the brand default; a later session will not remember which voice was chosen, the header will.
- A take in the wrong voice is retired, not deleted, and the cost is recorded with the reason.
- The human picks the voice from samples of the real script, two or three sentences per candidate, inside the samples budget.

## The calls
- One call per paragraph. Pass the previous and the next paragraph as context so the delivery is continuous across the cut.
- Delivery notes go with the text as tags, not into the spoken words.
- Estimate first: characters times the price. A call over the per-call cap needs a sample first unless the human already chose from samples for this item.
- Speech files are cached by their text and voice: the same paragraph is never paid for twice.

## What comes back
- Every speech file has a word-timing file beside it. The composition's cues read it; the render's beat windows come from it. A speech file without timings cannot be cued.
- Level every speech file to one loudness before the composition uses it.
- Reading speed depends on the voice and on the punctuation. Measure it on the first paragraph and estimate the length of the piece from that, not from a general number.

## Re-recording
- Only the paragraphs that changed. The others keep their files and their timings, so earlier beats keep their frames.
- The retired take moves to a dated folder with a line saying why.
