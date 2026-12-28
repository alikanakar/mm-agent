# Roadmap

## 0.1 — the engine, clean and brand-free

What exists and provably works: the tool server (source, prepare, compose, render, check), the two-gate
item workflow with frozen plans and versioned renders, per-item budgets with receipts and sanity caps,
strict project resolution (no project named → the only folder under `projects/`, or a refusal that lists
them), `create_project` scaffolding and `move_item`, secrets in three layers per call (shell → project
`.env` → root `.env`), size- and disk-guarded stems, cache pruning with auto-prune after every render,
the shared library seed in `tools/remotion/mm/`, and `tools/tests.py` over all of it.

The design source is `docs/architecture.html` ("Social Agent Architecture"). Read it before extending
the system; this file says only what is in and what waits. The human's claude.ai artifact of the same
document is the working copy — edits land there first and are synced into `docs/`.

## Parked for 0.2+

1. **Missing crafts: `craft-story`, `craft-sound`, `craft-3d`.** The workflow references a story-shape
   menu that has no skill behind it yet; sound and 3d methods live only in item notes. (The dangling
   `craft-story` reference in WORKFLOW.md is fixed in 0.1 with a stub or a removed sentence.)
2. **The production skills: `register-product-film`, `format-product-demo`, `format-product-ad`.**
   The knowledge of the shipped demo and ad items, distilled into the three skills their formats and
   register never got: the look and sound conventions, the beat anatomy of a demo and of a 60-second ad,
   the replica pattern (what changes per client, what never does), and a pattern catalog — each proven
   trick by name, when it works, and the item that shows it. The catalog is the inspiration channel the
   motion-library decision (next item) builds on. Method when taken up: read the key items' plans and
   notes, draft in the house skill format, the human approves each skill's content.
3. **The motion library** — which motion vocabulary (camera moves, reveals, caption behaviours, the
   "components/elements" living as copies inside items) agents should draw from, and in what form. The
   selection is the human's, made deliberately, not yet. Two findings to start that session from:
   the brand test decides what may enter `tools/remotion/mm/` ("if the brand changed, would this file
   change?" — mechanics pass, look-bearing UI never does; trials showed prefab UI makes composition
   worse, bespoke scene code against the real product does better); and agents absorb inspiration
   through skills (a pattern's name, when it works, which item shows it), not by browsing code folders.
4. **`ops.md` — the operational memory pair (name not final).** Two small auto-loaded files, one per
   layer like the config and the secrets: a root `ops.md` (engine- and human-general practices: machine
   quirks such as the system-Chrome render workaround, the human's working style; imported by the root
   CLAUDE.md, git-audited) and a project `ops.md` (the brand's logistics: deploy recipe, naming habits;
   imported by the project CLAUDE.md). Format: capped, one line per rule with a pointer to the item
   notes that hold the story. Written as proposals at an item's close — the ask-zone permission prompt
   is the governance; the agent never rewrites its own instructions silently. Routing rule: tool
   contract → docstring; machine-readable quirk → config flag; reusable method → skill; general
   practice → root ops; brand practice → project ops; one job's story → item notes. Learn absorbs this
   mechanism in 0.2 as its operational half.
5. **`ideas/`** — the idea bank (one folder per idea, status, refs). Nothing produces or consumes ideas
   until planning exists.
6. **`planning/`** — weekly slot files, campaigns, series definitions. Serves a posting cadence; nothing
   posts on a cadence yet.
7. **Measure** — post URLs and analytics into `results/` and the ledger. Waits on actual publishing.
8. **Learn** — corrections consolidated into `brand/taste.md` with counts and caps, cost per post into
   the ledger. Waits on Measure existing to learn from.
9. **Deliver v2/v3 — API posting** — private upload then publish, then full automation. Waits on
   platform app reviews; marked "later" in the design itself.
10. **deepagents portability** — the second harness. One working harness is enough until the workflow
   stops changing.
11. **Playwright product footage** — scripted product-screen capture as a Source tool. Waits for the
   first item that needs footage a phone cannot provide.
12. **Ledger at design scope** — ideas, calendar slots, posts, metrics columns. Waits on 2–5 giving it
   something to index.
13. **Pre-edit hook enforcement** — frozen-file protection by reading the ledger. The permission
    allow/ask/deny lists are the 0.1-level enforcement.

## Decisions on record

- **Renders retention:** every version a human saw is kept, reaffirmed. Revisit only when disk hurts;
  caches (stems, segments, bundles) are pruned automatically instead.
- **Secrets:** the three-layer design is implemented in 0.1; a brand may own provider keys for separate
  billing in its project `.env`.
- **Naming** (the repo vs the design document's name): open; settled with the 0.1 stamp.

## Fold-back notes not yet owned by a milestone

- A TTS loanword trap and its acoustic check (a sibilant read wrong, fixed by a respelling that breaks
  the syllable; verified by spectral centroid, not STT) belongs in `craft-speech` when skills are next
  touched.
