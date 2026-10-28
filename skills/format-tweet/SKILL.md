---
name: format-tweet
description: How to write a tweet or a thread (posts on X) - shape, hooks, archetypes, image rules, checks, and the questions to settle before planning one. Voice and tone come from the register skill and BRAND.md, not from here.
---

# Format: tweet

One post on X, or a thread of them. Text first; an image only when the plan says so.

## Shape of a single post
- One to three short lines. Under 200 characters is the default; the platform limit is in `platform-x`.
- The first line is the hook and must work alone. The rest pays it off.
- One idea per post. A second idea is a second post.
- Hashtags and emoji only when the register or the plan allows them.
- Links: in a reply when the plan wants reach, in the post when the plan wants clicks. The plan says which.

## Thread
Use a thread when one idea needs more than one beat; never to pad a single idea.
- Three to seven posts. Each post must read alone when quoted.
- The first post is the hook and the promise of what follows. The last post is the payoff; a link or call to action goes there, not in the first.
- One beat per post; no "continued" lines. Numbering is optional and, if used, goes at the end of the line.
- Write the thread in `copy/x.md` with one post per block, separated by a line containing `---`.

## Outline (in the plan)
- Single post: two lines, the hook's idea and the payoff's idea.
- Thread: one line per post, numbered, each with its job (hook, beat, payoff) and the one point it makes. The hook may be quoted as a candidate line; everything else stays a point.

## Hooks
Contrarian claim, a specific number, a line of dialogue, a before-and-after in one sentence, a question the reader already has, an admission.

## Copy rules
- Say the thing, then stop. Cut every line that only explains the previous line.
- Verbs over adjectives. The brand's voice rules and avoid-list are in BRAND.md; the register sets person, case and tone.
- Product facts and claims only from `brand/claims.md`. General statements about the topic are the writer's own and need no source.
- Read it aloud once; a line that needs a breath in the middle is two lines.

## Archetypes
A starting vocabulary, not a closed list. Name the one you use in the plan; add a new one when the piece needs it.
- contrarian-claim: a common belief, reversed, with the reason.
- specific-number: one fact with a number and what it implies.
- dialogue-line: one line someone actually says in the situation, then the move that answers it.
- before-after: the same moment untrained and trained, one sentence each.
- reader-question: the question the reader is already asking, answered straight.
- admission: something most people get wrong, admitted in the first person.
- mini-list: three items, each a full thought, no intro line.

## Image
Only when the plan asks for one. The image carries the hook or the evidence, never decoration.
- Sizes: 1600x900 for landscape, 1080x1080 for square, 1080x1350 for portrait. Keep text inside the central 90 percent.
- Text in the image is read before the post text; it must stand alone.
- One image per post unless the plan is a photo set. Alt text always.
- How to design the image is in `craft-static`; the brand look is in `tokens.json`.

## Questions to settle before the plan
Ask only the ones the brief does not answer. Offer a default for each.
1. Which audience segment from BRAND.md? Default: the one the brief implies.
2. What is the one idea? Default: proposed by you from the brief.
3. Single post or thread? Default: single.
4. Link in the post, in a reply, or none? Default: none.
5. Image or text only? Default: text only.
6. Part of a series? Default: standalone.

## Checks
- Every post under the platform character limit, links counted.
- Hook line stands alone; in a thread, every post stands alone.
- One idea per post.
- Copy follows the plan's outline, part by part, in order.
- Voice and avoid-list from BRAND.md respected; every product fact traceable to `brand/claims.md`.
- Archetype differs from the last five items of this format unless in a series.
