# Workflow

One item at a time. Stages in order; the two gates are stops where you wait for the human's answer and nothing continues until it is recorded.

## Stages

1. **Clarify.** Read `brand/BRAND.md`, `brand/claims.md`, `brand/taste.md`, then the three skills the item needs: `format-<format>`, `register-<register>`, `platform-<platform>`. Fill in everything you can from them. Then ask the human only what still changes the plan, once, in one message, each question with a proposed default so they can answer "defaults". What the brief already settles is not a question: state it in one line above the questions as assumptions. If the prompt contradicts any file, add that as a question with the file's rule as the default. Do not create the item folder yet.
2. **Plan.** Call `create_item` with a slug. Write `plan.md` from the template below. For a piece built on real events, Plan also does the research and the sourcing before Gate 1: a fact sheet from primary sources with a URL per fact, the script from those facts, a shot list, and a `stock_search` per archival shot so the plan names real candidates by title and licence and marks the gaps as graphics; nothing is downloaded or generated before Gate 1. Before choosing an archetype, run `ledger_query` for recent items of the same format and pick one not used by them, unless the item belongs to a series.
3. **Gate 1.** Show the plan, ask for approval, wait. Record the answer with `record_gate`. If rejected with changes, edit `plan.md` and ask again. After approval the plan is frozen.
4. **Draft and produce.** Write the copy into `copy/`, following the plan's outline part by part. Any intermediate material goes into `work/`.
5. **Check.** Verify every acceptance criterion in the plan and every hard limit in the platform skill. Write `checks/report.md`: one line per criterion, pass or fail, and the fix applied for any fail.
6. **Gate 2.** Show the final copy and the check report, ask for approval, wait. Record with `record_gate`. If rejected, fix, re-check, ask again. Every iteration the human sees is a new version, never an overwrite: renders as `renders/<name>.vN.mp4` (or `.png`), plan changes as `plan.vN.md` with their own `budget_usd` when the budget moves, the check report appended per version. On approval, copy the approved `vN` to `renders/<name>.<ext>`; that unsuffixed file is the only one Publish hands over.
7. **Publish.** The human posts by hand. Tell them exactly which file to post. When they report back the post URL, record it with `record_gate` using gate `posted`.

Run `ledger_rebuild` at the start of a session and after Gate 2.

## Item folder

Created by `create_item`, never by hand. Name: four-digit id plus slug, for example `output/0001-cold-call-opener/`.

```
plan.md        the contract; frozen at Gate 1
log.md         gate lines, appended by record_gate only
copy/          the words, one file per platform: x.md, linkedin.md …
work/          scratch; scene/ for Remotion source, audio/ for voice, music, sfx and their timing files, receipts.jsonl for every paid call, stock/ for fetched stock video with its provenance sidecars
checks/        report.md, one section per version
renders/       every version shown to the human as <name>.vN.<ext>; the approved one copied to <name>.<ext>
results/       what the human drops in after posting
```

File names are lowercase, hyphenated, no spaces, no dates.

## plan.md template

```markdown
---
id: 0001
slug: cold-call-opener
format: tweet
register: text-native
platform: x
archetype: contrarian-claim
thread:          # number of posts, or empty for a single post
idea:            # i-0001 or empty when started from a prompt
series:          # empty unless part of a series
budget_usd: 0
---

## Brief
The ask, as the human gave it, plus the answers from Clarify.
Overrides: any file rule the human set aside for this item, or "none".

## Goal and audience
Two sentences.

## Concept
The archetype and the one idea the piece carries. Why this angle.

## Outline
One line per part, in order: the job of that part and the point it makes. Points, not finished sentences; the hook may be quoted as a candidate line. The format skill says what the parts are for this format.

## Acceptance criteria
- Numbered, checkable lines. Each one is verified in Check. They refer to the outline's parts, so Check confirms the copy follows the approved structure in order.

## Open questions
Anything unresolved, or "none".
```

## Log lines

`record_gate` appends one line per event to `log.md` in this shape; nothing else is written there:

```
2026-10-28T14:05:00Z gate1 approved sha256:<plan hash> "note"
2026-10-28T14:40:00Z gate2 approved "note"
2026-10-28T15:10:00Z posted https://x.com/... "note"
```

The last gate line is the item's status. No status field exists anywhere else.
