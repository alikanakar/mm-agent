# mm-agent

A harness for running a human-in-the-loop multimedia content operation. "mm" is multimedia: a brief
goes in, a finished and checked video comes out — script, voice, music, footage, composition, render —
with an agent doing the work and a human deciding at two gates. mm-agent itself is not an agent: it is
the rulebook, the tools and the folder discipline an agent operates inside (Claude Code today; the
same files are written to run under a programmatic harness later).

Open `docs/architecture.html` in a browser first — its three diagrams are the fastest way to get a
real grasp of the harness: what loads what, the engine's layers, and the workflow with its gates.

## What's in the box

| | |
|---|---|
| `CLAUDE.md` | the rules an agent loads: precedence, write zones, money, licences |
| `WORKFLOW.md` | the stages and the two human gates; the item folder; the plan contract |
| `ROADMAP.md` | what 0.1 contains and what deliberately waits |
| `skills/` | how to make each kind of material; a channel's limits; how to read the checks |
| `tools/` | one MCP server (`server.py`), every tool implemented in plain modules |
| `projects/<brand>/` | one folder per brand: identity, assets, items, ledger (git-ignored) |
| `docs/` | the architecture document |

Speech, music and effects come from ElevenLabs; images and video generation from Replicate; archive
footage from Wikimedia Commons; composition and rendering from Remotion; measuring from ffmpeg and
numpy, free and local. Every paid call needs an item budget approved by the human, writes a receipt,
and refuses when the money would run out.

## Requirements

- Node 20+ and npm; Python 3.11+
- ffmpeg on the PATH
- Google Chrome at its standard location (Remotion's downloaded headless browser crashes on some
  machines; `remotion.config.ts` points at the system Chrome — adjust the path for your OS)
- Two API keys: ElevenLabs and Replicate

## Setup

```sh
npm install
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env        # fill in the two keys
.venv/bin/python tools/tests.py   # the self-tests, free and local
```

Open the repo in Claude Code: `.mcp.json` registers the tool server, `.claude/skills` points at the
skills, `.claude/settings.json` enforces the write zones.

## The sixty-second tour

1. `create_project("acme")` scaffolds `projects/acme/` — fill `brand/BRAND.md` first.
2. Give the agent a brief. It writes `output/0001-slug/plan.md`: script, shot list, assets, budget,
   and the taste choices with samples for you to pick from. **Gate 1**: you approve; the plan freezes.
3. The agent produces — voice first, then the composition — and renders `renders/<name>.v1.mp4`,
   with a check report. **Gate 2**: you approve; the approved version is copied unsuffixed. That file
   is the one you post. Every later change is a new version; nothing a human saw is ever overwritten.

## License

MIT.
