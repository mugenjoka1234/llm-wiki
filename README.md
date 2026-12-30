# context-wiki


> **Directory edition note:** This package ships skills, agents, and assets only. Companion Python scripts live in the GitHub repository root (`scripts/`) and require a repo checkout; script-backed steps will tell you if they are unavailable. Full bundling returns after Verified status.

**Institutional memory for AI agents — and the agent team that uses it.**

*(Directory edition lives at [github.com/mugenjoka1234/context-wiki](https://github.com/mugenjoka1234/context-wiki); this repo is the full development edition.)*

Great PMs don't remember everything; they run a process: write decisions down, record who dissented, brief the team before the meeting, review the work. Your codebase has git — but your product knowledge (decisions, research, rejected options, "what would change our mind") usually lives in scattered docs and heads, where neither humans nor AI agents can reliably find it.

context-wiki is that process, packaged as a Claude Code plugin, in two halves:

- **The wiki (the memory):** a persistent markdown knowledge base — decision pages with lifecycle fields, trust-graded claims (`[verified]` / `[hypothesis]` / `[REFUTED]`), research digests, session logs. Based on the [Karpathy LLM Wiki pattern](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f): knowledge compounds instead of being re-discovered every session. Every wiki is an **Obsidian vault** — you browse your team's knowledge in a friendly app, no terminal required.
- **The factory (the organization):** persona teams that read that wiki with budgeted context, sign their own positions (agents are never paraphrased), close out sessions idempotently — minutes, decisions, action items — and propose improvements to their own instructions that only *you* can approve.

**You bring the vision, the problem statements, and the judgment on results. The system runs the team — and remembers everything.**

## Who this is for

- **PMs, UX researchers, strategists** — people whose work has no natural git. You get a staffed agent team, a documentation structure, and context that survives between sessions, out of the box. Interaction happens in Obsidian and plain markdown; the CLI footprint is two install commands.
- **Engineers supporting them** — or building products where the agent needs more than code: the *why* behind the feature, not just the what.
- **Anyone new to agent workflows** — the basics are taken care of: context preservation, specialist subagents from day one, and a filing discipline you don't have to invent.

---

## How it works

```mermaid
flowchart LR
    A[Raw sources<br/>articles, docs, notes] -->|ingest: PII gate,<br/>digest, entity updates| B[(Your wiki<br/>markdown + git)]
    B -->|query / brief<br/>with citations| C[You + agent team]
    C -->|decisions, dissent,<br/>session close-out| B
    B -.->|browse the graph| D[Obsidian<br/>optional]
```

Knowledge compounds in files you own instead of evaporating between chat sessions. A decision page — the unit the whole system is built around — looks like this (illustrative example, filled in from the bundled decision template; not a real decision):

> **2026-05-06 — Kill feature X**
>
> **Bottom line:** We are removing feature X in Q3. Usage never recovered after the redesign, and keeping it blocks the simpler onboarding flow.
>
> **Options considered:** Keep and invest (rejected: two quarters of fixes didn't move activation) · Freeze as-is (rejected: support cost stays, confusion stays) · Remove (chosen).
>
> **Positions:** **PM:** removal is overdue. **Eng lead:** fine with removal if we keep the export path for one release.
>
> **Revisit when:** a competitor ships the same capability *and* customers start asking for it by name. `[hypothesis]` — churn impact is expected to be negligible; check 30 days after removal.

Every claim carries a trust grade (`[verified]` / `[hypothesis]` / `[REFUTED]`), every page carries its sources, and a deterministic lint checks the structure — so an agent (or a new teammate) can tell what is known, what is guessed, and what would change the answer.

## Install

```bash
claude plugin marketplace add mugenjoka1234/context-wiki
claude plugin install context-wiki@context-wiki
```

Or from inside a Claude Code session: `/plugin` → browse marketplaces → `context-wiki`.

**What you'll have in 10 minutes:** a scaffolded wiki in a folder you own — entity templates for decisions, competitors, experiments, and more; a lint that checks structure and gates PII; and skills that can ingest a source, answer questions from the wiki with citations, and close out a working session into minutes and decisions. Obsidian is optional (see below); plain markdown and git are enough to start.

After editing a local checkout of the plugin: `/reload-plugins` in-session.

## Requirements

- **Claude Code.** All 17 skills work there.
- **python3** — standard library only. No `pip install` needed for any bundled script.
- **git** — each wiki and each factory home is its own git repo (history + rollback).
- **Gemini CLI** — the wiki skills (research, analyze, critique, synthesize, query, wiki-init, wiki-lint, etc.) work there too via the Gemini shim in this repo (`gemini/`, outside the Claude plugin bundle — clone plus symlinks, see `gemini/README.md`); `/staff` also runs there, the other factory skills (`factory-init`, `/team`, `/session-close`, `/improve`) are Claude Code-only.

## Quick start

```bash
# Just want a wiki? Scaffold one in the current directory:
/context-wiki:wiki-init

# Want the full setup — wiki + a deliverables tree + factory-team registration?
/context-wiki:factory-init
```

Three layers, one owner each:

- **The plugin** (this repo) is machinery only — skills, agents, and scripts. It ships with zero personas and zero project knowledge.
- **Your factory home** (a separate local directory you register once, e.g. `~/my-factory/`) holds *your* personas and team compositions. It's registered data, never shipped with the plugin.
- **Each project** owns one wiki plus a deliverables tree — the only place agents read project facts from.

---

## See a real one

[ai-research-wiki](https://github.com/mugenjoka1234/ai-research-wiki) is a live, public wiki built with this plugin — research on making AI output not look or read like AI slop, across two tracks (frontend design and business writing). It is a useful worked example because it is small and current: raw sources with a manifest in `raw/`, an overview page carrying the current theses with their caveats, and decision pages recording choices like running one shared wiki for both tracks. Browse it to see what the scaffold, ingest and lint discipline produce in practice, rather than in a toy demo.

---

## Skills

12 skills in the wiki subsystem plus 5 Claude-only skills in the factory subsystem — 17 total.

### Wiki subsystem (Claude Code + Gemini CLI)

| Skill | What it does |
|---|---|
| `/context-wiki:wiki-init` | Scaffold a new context wiki in the current directory |
| `/context-wiki:wiki-lint` | Deterministic health check (frontmatter, stale pages, orphans, PII gate); also handles Obsidian setup |
| `/context-wiki:research` | Three-stage pipeline — Haiku planner finds URLs, a no-LLM fetcher snapshots them once, Sonnet reader synthesizes with URL citations — then offers to ingest |
| `/context-wiki:analyze` | Analyze a local document or wiki page — themes, gaps, risks, implications; routes small docs to Haiku automatically |
| `/context-wiki:critique` | Critique a wiki page — fidelity audit against cited sources, or a web challenge when it has none |
| `/context-wiki:synthesize` | Cross-page synthesis into a new digest; never modifies existing pages |
| `/context-wiki:query` | Answer a question from the wiki's pre-synthesized knowledge, with `[[wikilink]]` citations |
| `/context-wiki:overview-refresh` | Rewrite `wiki/overview.md` in place after major ingest sessions, with diff + confirmation |
| `/context-wiki:wiki-ingest` | Ingest a raw source file — PII gate, digest, entity-page updates, log append |
| `/context-wiki:wiki-forget` | Remove a wiki from the plugin registry (registry only — never deletes files) |
| `/context-wiki:wiki` | Single entry point — classifies intent and routes to the right skill above |
| `/context-wiki:graphify-wiki` | Build/query the wiki's semantic `_graph.json` index for targeted, line-range reads instead of full-file loads |

### Factory subsystem (Claude Code only)

| Skill | What it does |
|---|---|
| `/context-wiki:factory-init` | Scaffold or adopt a project — wiki, deliverables tree, factory-home registration, default-team selection |
| `/staff` | Guided team staffing — context-first interview, doctrine-driven slate composition, and layered hiring (base personas to the factory home, client-flavored copies to the project wiki), each validated and diff-gated |
| `/team` | Spawn a persona team (or a single persona) with budgeted wiki context, honest partial-panel disclosure, and self-authored attribution; also recruits new personas |
| `/session-close` | Idempotent session wrap-up — sweep stray files, refresh the session page and overview, jot durable feedback patterns to the factory home, re-lint |
| `/improve` | Review the factory home's pattern jot and propose persona edits as human-approved diffs, one commit per persona |

## Session close

There is no bundled automatic detector: run `/session-close` yourself at the end of a working session. Users who want an automatic nudge can wire `scripts/session_ops.py breadcrumb` / `session-check` into their own `SessionEnd`/`SessionStart` hooks.

---

## What's in this repo

```
llm-wiki/
├── plugin/              ← The reusable plugin (install this)
├── docs/                ← Explainers and eval reports
├── evals/               ← Eval suite for the skills
└── signals/             ← This repo's own release notes, generated with ship-to-signal
```

Each wiki you create with `/context-wiki:wiki-init` is its own standalone directory with its own git history and its own Obsidian vault — separate from this outer repo, which only contains the plugin. Your factory home (personas + teams) lives in yet another directory outside this repo entirely.

---

## Set up Obsidian for a wiki (optional)

You don't need Obsidian to use context-wiki — the wiki is plain markdown in git, and every skill works without it. Obsidian is the visual reader — it renders the Dataview tables in `wiki/index.md` and shows the wikilink graph.

### Install

```bash
brew install --cask obsidian
```

### Open a wiki as a vault

1. Open Obsidian
2. Click **"Open folder as vault"**
3. Navigate to the wiki folder and select it
4. Click **Open**

### Configure settings (do this once per vault)

Open Obsidian Settings (`⌘,`) and configure:

| Section | Setting | Value |
|---|---|---|
| Files and links | Default location for new attachments | `raw/assets/` |
| Files and links | Use `[[Wikilinks]]` | ON |
| Files and links | New link format | Shortest path when possible |
| Community plugins | Dataview | Install + enable (required for index views) |
| Community plugins | Templates | Enable (core plugin) → set folder to `_templates/` |
| Hotkeys | Download attachments for current file | `Cmd+Shift+D` |

### Verify it works

Open `wiki/index.md`. The Competitors, Initiatives, JTBDs etc. sections should show as **live tables** (not raw code blocks). If they show as code, Dataview isn't enabled — go back to Community Plugins and enable it.

### Install Web Clipper (browser extension)

1. Install **Obsidian Web Clipper** from your browser's extension store
2. Open the extension settings → **Templates → Default**
3. Set **Note location** to `raw/`
4. Set **Vault** to the vault name
5. Test: clip any web article — it should save a markdown file into `raw/`

---

## Wiki quick reference

### Day-to-day operations

```bash
cd ~/wherever/<your-wiki>

# Health check
python3 scripts/lint.py

# Ingest a file already in raw/
# → tell Claude: "ingest raw/<filename>"

# Research a topic
# → tell Claude: "research <topic>"

# Check wiki status
cat wiki/_health.md
```

### When Obsidian index is empty

If `wiki/index.md` shows empty tables after you add pages:
1. Press `Cmd+P` in Obsidian
2. Search for **"Dataview: Rebuild current index"**
3. Run it — tables should populate immediately

### Default entity types

`wiki-init` scaffolds these 9 types by default — customize the list per wiki when prompted:

| Type | Filename pattern | Purpose |
|---|---|---|
| competitor | `shopify-competitor.md` | Named competitors |
| initiative | `large-catalog-initiative.md` | Strategic programs |
| jtbd | `build-orders-jtbd.md` | Jobs-to-be-Done |
| feature | `bulk-edit-feature.md` | Product features |
| segment | `power-users-segment.md` | Aggregate audience patterns (no PII) |
| experiment | `2026-Q2-onboarding-ab-experiment.md` | A/B tests |
| metric | `activation-rate-metric.md` | Measurable quantities |
| decision | `2026-05-06-kill-feature-x-decision.md` | Roadmap decisions (ADR-style) |
| source | (in `wiki/digests/`) | One per ingested source |

### Frontmatter must be valid YAML

Wikilink lists use **multi-line form**:

```yaml
sources:
  - "[[digest-shopify-q3]]"
  - "[[digest-other]]"
```

**Not** `sources: [[digest-shopify-q3]], [[digest-other]]` — that's invalid YAML and breaks Obsidian's Dataview parsing.

---

## Multi-wiki setup

Each wiki lives in its own folder, each is a separate Obsidian vault, each has its own git repo. The plugin tracks known wikis in a registry.

```bash
# Create a second wiki:
mkdir ~/wikis/notes
cd ~/wikis/notes
claude
# → /context-wiki:wiki-init

# Switch wikis: open Obsidian, use vault switcher (bottom-left) to switch vaults
```

To open a second wiki in Obsidian: **Manage vaults** (icon in bottom-left corner) → **Open folder as vault** → select the new wiki folder.

---

## Status

Early, and used daily by its author. It started as one person's workflow and is shared because the pattern generalizes; expect some rough edges outside that workflow. Feedback, issues, and PRs are welcome — [open an issue](https://github.com/mugenjoka1234/context-wiki/issues) with what you tried and what happened, and it will shape what gets fixed first.

## Tests

```bash
cd plugin && python3 -m unittest discover -s scripts/tests
```

## License

MIT.
