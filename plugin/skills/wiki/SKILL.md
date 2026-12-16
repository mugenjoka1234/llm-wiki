---
name: wiki
description: Single entry point for all wiki operations. Routes any request to the right skill — no need to remember specific skill names or flags. Use when the user says anything wiki-related and isn't sure which skill applies, or just types "/context-wiki:wiki <anything>".
---

# wiki router skill

The user shouldn't need to remember skill names. This skill classifies intent and dispatches to the right skill. It wraps — it does not replace — the underlying skills.

## Intent classification

Read the user's request and map it to one of these intents:

| Intent signals | Dispatch to |
|---|---|
| "research", "look up", "find out about", "what's the latest on", "investigate" | `/context-wiki:research` |
| "what do we know", "tell me about", "what's the status", "summarize", "compare", "what are our gaps" | `/context-wiki:query` |
| "ingest", "add this file", "add this source", "there's a new doc" | `/context-wiki:wiki-ingest` |
| "analyze this", "read this and", "what's missing in", "risks in" | `/context-wiki:analyze` |
| "critique", "verify", "challenge", "red-team", "fact-check" | `/context-wiki:critique` |
| "synthesize", "combine", "pull together findings on", "make a summary page for" | `/context-wiki:synthesize` |
| "update the [type] summary", "make a [type] overview page" | `/context-wiki:synthesize` with `--update --type <type>` |
| "update the overview", "refresh the overview" | `/context-wiki:overview-refresh` |
| "health check", "lint", "is the wiki healthy", "any issues", "check the wiki" | `/context-wiki:wiki-lint` |
| "build the graph", "refresh the graph", "graphify" | `/context-wiki:graphify-wiki` |
| "initialize a project", "set up this project for the factory", "factory init", "adopt this wiki" (adopt → `--adopt`) | `/context-wiki:factory-init` |
| "create just a wiki", "scaffold a plain wiki" (no factory layer) | `/context-wiki:wiki-init` |
| "staff my team", "build my agent team", "help me hire", "who should be on the team" | `/context-wiki:staff` |
| "run the [name] team on X", "[persona], what do you think about X", "recruit a [role]" | `/context-wiki:team` |
| "wrap up", "close the session", "done for today" | `/context-wiki:session-close` |
| "review the pattern log", "improve the personas" | `/context-wiki:improve` |
| "forget this wiki", "deregister", "remove from registry" | `/context-wiki:wiki-forget` |
| "deep dive", "thorough analysis", "exhaustive" | Dispatch the matching skill with `--deep` |

## Flag translation

Translate natural language modifiers to skill flags before dispatch:

| User says | Flag |
|---|---|
| "deep dive", "thorough", "exhaustive" | `--deep` |
| "update the existing page", "refresh the summary" | `--update` |
| "since last month", "what changed since [date]" | `--since YYYY-MM-DD` |
| "auto", "no need to confirm", "just do it" | `--auto` |

## Ambiguous requests

If the intent matches more than one skill, ask one clarifying question:

- "Do you want to **ask** the wiki something, or **add** something new to it?"
  - Ask → query
  - Add → ingest or research

- "Do you want a **quick answer** or a **saved synthesis page**?"
  - Quick answer → query
  - Saved page → synthesize

Never guess silently. One question is always better than the wrong dispatch.

## Passthrough

Once intent and flags are clear, invoke the target skill directly (via the Skill tool). Do not re-implement the target skill's logic here. The router's only job is classification + dispatch.

## Examples

```
/context-wiki:wiki what do we know about Lightspeed?
→ /context-wiki:query "what do we know about Lightspeed"

/context-wiki:wiki research AI insights in POS 2025
→ /context-wiki:research "AI insights in POS 2025"

/context-wiki:wiki deep dive on competitor scheduling features
→ /context-wiki:research --deep "competitor scheduling features"

/context-wiki:wiki update the competitors summary
→ /context-wiki:synthesize --update --type competitor

/context-wiki:wiki is everything healthy?
→ /context-wiki:wiki-lint

/context-wiki:wiki there's a new PRD in raw/
→ /context-wiki:wiki-ingest
```
