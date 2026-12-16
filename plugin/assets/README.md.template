# {{DOMAIN}} Wiki

{{PURPOSE}}

Generated: {{DATE}}
Maintained by Claude Code via the `context-wiki` plugin.

## What lives where

- `raw/` — source documents. Immutable. Claude reads but never modifies.
- `wiki/` — all Claude-maintained content. Entity pages, digests, index, overview, log.
  - `decision` pages — what was decided and why, with the trigger that would reopen it.
  - `session` pages — session minutes and the positions agents took, alongside the log in `wiki/log/`.
- `_templates/` — page templates. Claude copies from here when creating a page.
- `scripts/lint.py` — deterministic lint + PII gate + `_health.md` regeneration.
- `docs/schema-decisions.md` — ADR log for schema changes specific to this wiki.
- `CLAUDE.md` — the rulebook. Claude reads this at session start.

## Day-to-day

- Drop a source into `raw/` and tell Claude "ingest `<filename>`"
- Ask Claude "research X" — the plugin's research skill handles web fetch, citation, and ingest offer
- Tell Claude "critique [[page]]" — the plugin's critique skill audits claims against sources or challenges with web research
- Staff a team with `/staff`, then run it with `/team` — agents pre-read the relevant pages before acting
- Close a session with `/session-close` — files the decisions made and positions taken back into the wiki
- Refine personas with `/improve` as the team learns what works
- Run `python3 scripts/lint.py` anytime for a health check

## Obsidian setup

1. `brew install --cask obsidian`
2. Open this folder as a vault.
3. Enable Dataview community plugin for the index views.
4. Set attachments folder to `raw/assets/`.
5. Install Obsidian Web Clipper to drop web pages into `raw/`.
