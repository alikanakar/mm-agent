# Workflow

One item at a time. Stages in order. The two gates are stops: you wait for the human's answer and nothing continues until it is recorded.

## Stages

1. **Clarify.** Read `brand/BRAND.md`, `brand/claims.md`, `brand/taste.md`, then the skills the item needs: `format-<format>`, `register-<register>`, `platform-<platform>`, and the crafts the work will use. If the idea needs a register or format that does not exist, say so and plan it anyway. Ask the human only what still changes the plan, once, in one message, each question with a proposed default. What the brief already settles is an assumption, stated in one line above the questions. If the prompt contradicts any file, add that as a question with the file's rule as the default. Do not create the item folder yet.

2. **Plan.** Call `create_item` with a slug. It creates the folder, the composition folder (`work/scene/`) and the public folder, and writes the plan headings. Fill the plan, section by section, in this order:
   - **Brief.** The ask as the human gave it, the Clarify answers, overrides.
   - **Goal.**
   - **Audience.** The segments this is for, as hypotheses. Mark the primary one.
   - **Concept.** Format, register, platform, and the one idea the piece carries. The story shape, named in a line, and why. (A story-shape menu will live in `craft-story` when that craft is written — see ROADMAP.md.)
   - **Research.** Only for pieces that touch real events. A fact sheet: one line per fact, primary or secondary marked, source address with its fetch status and date from `source_check`. Dead addresses replaced by an archived copy. The script softens anything that rests on a secondary source. Photographs are checked against the dates of the events.
   - **Script.** The words, with a rough length estimate. The header's `clock` says which way the fit goes: with the voice as clock the words are free and the pictures fit them; with a length or a track as clock the words carry a budget and are cut to it here.
   - **Shot list.** One row per beat: the cue word, the device, the asset and where in it to start, and what governs the beat when it is not the voice (a clip that plays whole, text that must be read, a fixed pause). No guessed durations: a beat's length is known only once the clock exists.
   - **Assets.** Each asset says what it must look like. Real-looking: archive first (`stock_search`), generation only when the archive has nothing. Stylised: generation. Check the resolution you can actually download before giving a clip a full-frame role. List found, not found, to generate, and which sounds come from the library. An asset that shows a person, a company's mark or a real screen is listed with its tier from the people-and-marks rule; for a person, who, where, when and which beat is about them. Nothing is downloaded or generated before Gate 1 except the samples.
   - **Characters.** Only when a character recurs. A character sheet is made as a sample and saved under `characters/` or the series folder.
   - **Choices for you.** The rows the human picks: the voice (two or three sentences of the real script per candidate), the music direction (ten-second samples), the look (a few stills), and when the piece has such a moment, five whole story lines (open, turn, end) from safe to bold. Add a row only when the idea brings another taste decision.
   - **Acceptance criteria.** Numbered, checkable. Name any outlier that is deliberate (a long silence, a dark stretch, a loud hit) so the check report lists it as on purpose, not as a fail. One line stands in every plan: no timed element runs past its window.
   - **Budget.** `budget_usd` and `samples_budget_usd`, with the samples already made and their cost. A call larger than its task's sanity cap (a long music cue, a video) is named here with its estimate, and the header raises that cap with `cap_<task>`. On a plan version written for a change: spent so far, what the change is expected to cost, and the new ceiling if it moves.
   - **Open questions.**
   For a new series, write the bible first; every episode plan reads it. (The bible template joins `craft-story` when that craft is written.)

3. **Gate 1.** Commit the repo first: the gate's diff is the cheapest audit of the zones. Then show the plan, ask for approval, wait. Record with `record_gate`. If rejected with changes, edit `plan.md` and ask again. After approval the plan is frozen.

4. **Produce.** In this order: the clock, the windows, the fit, then the build.
   - **The clock first.** What the header's `clock` names is made before anything else and does not move afterwards. Voice: speech one call per paragraph, with the previous and next text for continuity, then every file levelled to one loudness. A track: fetched or generated at its length. A length: written down.
   - **The windows.** Write `shots.json` beside the composition from the plan's shot table, and the plan module (`cues.ts`) that turns the clock into every beat's frames. Timings exist from here on.
   - **The fit.** Run `variety_check`. A footage beat whose window is longer than its clip has left is a flag and is fixed now, by a longer clip, a later start or a shorter use, before anything is built. Run it again after any re-record.
   - Sounds: look in the brand's sound library first, then generate. Music at the length the piece needs, or shorter and starting later. Cut music only at its quiet spots.
   - Archive files through `stock_fetch`; it writes a frame-width working copy beside any original that is wider. The copy is for looking; the composition uses the original. Generated stills: look at them, then `trim` if they carry borders.
   - **The build.** Build the composition in `work/scene/` with the shared library (`tools/remotion/mm/`) when the plan's register has a kit, or from scratch. Forking a kit into the item is allowed. Items import shared code; they never paste it.
   - Render stills of key moments and look at them before the first full render.
   - Render with the `render` tool, always as the next `vN`, full size. The tool splits the piece at the beats, draws them in parallel, builds the sound once from the plan and joins the result. For a fix: name the beats it touches (`beats=`, `reuse_from=`); a beat is reused only when its frame window is unchanged since that version, a moved or new beat is drawn, other changed files are noted and the agent decides. No proxy: a smaller picture is not faster. Say what was rendered and what was reused.
   - Diagnose a visual problem from `check` on a frame range, never from one grabbed frame.

5. **Check.** Run `check` and `motion` on the render and `audio_profile` on the stems the render built. They report numbers; three physical flags, everything else a note read against the plan (the `check` skill). Write `checks/report.md`, one section per version: the file's numbers (length, size, dimensions), dark or frozen frames, loudness and silence, unmatched cue words, the sources' fetch status, every acceptance criterion as pass, fail or deliberate, and a **Mix** section: the loudness chart, the deliberate list, and three short lines on what the voice, the music and the effects do and where they clash. Fix what is a real fail, then re-check.

6. **Gate 2.** Commit the repo first, as at Gate 1. Then show the render and the report, ask for approval, wait. Record with `record_gate`. If rejected, fix, re-check, ask again. Every iteration the human sees is a new version: `renders/<name>.vN.<ext>`, `plan.vN.md` when the plan moves (with its own `budget_usd` when the budget moves), the report appended per version. The human can ask for the stems at any time. Write `work/notes.md`: what was learned, and anything you propose for the shared library (it moves only when the human says so). On approval, copy the approved `vN` to `renders/<name>.<ext>`; that unsuffixed file is the only one Publish hands over. Caches prune themselves to the newest two versions at every render; after approval run `prune_caches keep=1` — the item is finished, one version of each cache is enough.

7. **Publish.** The human posts by hand. Tell them exactly which file to post. When they report the post URL, record it with `record_gate` using gate `posted`.

Run `ledger_rebuild` at the start of a session and after Gate 2.

## Words

- **Composition.** The whole film as code, in `work/scene/`. The folder and the `scene:` header key keep that older name.
- **Scene.** A stretch of the story: one place, one idea, one movement. It holds beats.
- **Beat.** One row of the shot table: one device with its backdrop, from one spoken cue word to the next row's. The render tool cuts the piece at beat boundaries, draws beats in parallel and reuses them one by one. A beat is the smallest thing the human can name and the tool can address.
- **Clock.** What sets the piece's length, named in the plan header and made first. Everything else fits to it.
- **Governor.** What sets one beat's length when it is not the clock: a clip that plays whole, text that must be read, a fixed pause. Named in the shot row. One per beat.
- **Window.** A beat's frames, from its first to its last, derived from the clock and the governors by the plan module. Every element with its own length (a clip, a track, a speech file) is checked against the window it sits in.
- **Cut.** One edit point. Every beat boundary is a cut or a fade, but a cut can also happen inside a beat: a backdrop changes, a card enters, a still hands over to a clip. The tool does not see those; only the composition does.

## Item folder

Created by `create_item`, never by hand. Name: four-digit id plus slug, for example `output/0006-wells-fargo-sales-scandal/`.

```
plan.md        the contract; frozen at Gate 1; later versions as plan.vN.md
log.md         gate lines, appended by record_gate only
copy/          the words, one file per platform
work/          scene/ the composition (Remotion source); public/ links to brand assets, audio, images, stock, frames;
               audio/ speech, music, sfx and their words files; images/ generated and working copies;
               stock/ archive files with sidecars and sources.md; segments/ one file per beat per version, with a manifest;
               stems/ the soundtrack per version, built from the plan: voice, music, sfx, ambience, mix; video/ clips a tool made (upscaled, cut out); frames/ frames taken from clips;
               receipts.jsonl every paid call; notes.md
checks/        report.md, one section per version; the loudness chart per version
renders/       every version shown to the human as <name>.vN.<ext>; the approved one copied to <name>.<ext>
results/       what the human drops in after posting
```

File names are lowercase, hyphenated, no spaces, no dates.

## plan.md front matter

```markdown
---
id: 0006
slug: wells-fargo-sales-scandal
format: short-documentary
register: mixed-media
platform: youtube
archetype:
thread:
idea:
series:
voice:
clock: voice
scene:
cap_music:
budget_usd: 2.0
samples_budget_usd: 0.15
---
```

`voice` is the narrator the human approved at Gate 1, as a key of the brand's `tts.voices` or a voice id; the speech tool reads it when a call names none, so a later session cannot fall back to the brand default by accident. A key in the latest `plan.vN.md` wins over `plan.md`.

`clock` is what sets the piece's length and is made first in Produce: `voice` (the narration; the default), `music` (a track), `length` (a number, usually a platform cap), `footage` (a clip that plays whole) or `screen-text` (words read on screen). Everything else fits to it. Approved at Gate 1 with the rest of the header.

`cap_<task>` raises the per-call sanity cap of one task (tts, music, sfx, image, face-mask, remove-bg-image, ...) for this item, above the default in `models.json`. Written next to the budget it serves, approved with it at Gate 1; the guards read it. Leave it out when the defaults are enough.

`scene` is the composition's entry file under the item, for example `work/scene/index.tsx`; the render and stems tools read it when a call names none. Leave it empty when the composition lives in the default folder. The header is the item's contract for tools: a value a tool needs later goes here, not into a gate note.

The headings follow the Plan stage above, in that order. Sections that do not apply (Research, Characters) are left with "none".

## Log lines

`record_gate` appends one line per event to `log.md` in this shape; nothing else is written there:

```
2026-10-28T14:05:00Z gate1 approved sha256:<plan hash> "note"
2026-10-28T14:40:00Z gate2 approved "note"
2026-10-28T15:10:00Z posted https://x.com/... "note"
```

The last gate line is the item's status. No status field exists anywhere else.
