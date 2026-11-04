---
name: check
description: How to read the measuring tools (check, motion, audio_profile, stems, loudness, variety_check, source_check). They report numbers; the agent reads the numbers with the plan in hand and tells the human. Two physical flags, everything else a note.
---

# Check

The measuring tools do not judge. They report what is in the file. Reading is the agent's job, telling is the agent's job, deciding is the human's.

## The rule
- **Three flags, always.** Clipping (true peak above 0 dBTP). The stems sum and the render more than 1 LU apart. A clip that runs out before its beat ends. All three mean something broke, not a choice.
- **Everything else is a note.** A number is right or wrong only against what this piece meant. The plan's acceptance criteria say what was meant; read the numbers against them. Where the plan is silent, read them with your own sense and say what you notice.
- **Notes are told, not acted on.** One or two lines in the reply and a block in `checks/report.md`. No fix, no re-render, no loop on a note. The human decides.
- **No targets live here.** Taste is in the plan when it is for one piece, in the brand layer when it is the brand's. A style that breaks a note on purpose is not wrong.

## When
- Plan time: the sources.
- After the clock exists and before the first render: the fit, with `variety_check`. Again after any re-record.
- Before the first full render: stills of key moments and a contact sheet, read by eye.
- After a render: picture, motion, stems and the profile, once per version. Say how long a measurement takes before running it on a long file.

## What each tool reports
- `check`: length and format, dark frames and dark runs, frozen runs, loudness, true peak, silences. Physics here: the peak. A dark or frozen run is a note unless the plan did not ask for a hold there and the footage was meant to play.
- `motion`: visual change per second, the mean, the stretches below a threshold. The threshold is a parameter, not a verdict; dark footage reads low, bright graphics read high, and the number is only comparable between files made by the same encoder with the same settings. Compare with pieces the human has accepted before trusting a number.
- `stems`: builds the stems and their sum from the audio plan, without video. Pass the render to compare the sum with it; the gap is the flag.
- `loudness`: one file's loudness and peak.
- `audio_profile`: each stem per second, the music's quiet points, seconds where music comes within a margin of the voice while the voice is present, sudden music rises. The margin is a parameter. Whether music near or over the voice is a fault depends on the plan.
- `variety_check`: the shot list as data. Notes: devices used and repeated, cluttered beats. The flag: a footage beat whose window, read from the plan module, is longer than the clip has left after its start offset. It becomes a frozen frame, and a frozen backdrop under a live card is invisible to the frozen-run measurement, so this is the only check that catches it. Before the plan module exists the windows are unknown and the tool says so.
- `source_check`: is a source live, and the archived copy when it is not. A dead source with no archive is physics for a fact sheet.

## How to write it up
- Numbers in the report block, under the version label.
- In the reply: the flags first, if any. Then the notes that change what the human might do, in plain words, with where in the piece they sit. Leave the rest in the report.
