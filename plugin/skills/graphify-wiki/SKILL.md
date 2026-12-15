---
name: graphify-wiki
description: Build or query the wiki's semantic _graph.json index for targeted, line-range reads instead of full-file loads. Use when the user asks to "build the graph", "refresh the wiki index", or when another skill needs to locate a fact inside a large consolidated page without reading it in full.
---

# graphify-wiki skill

Compiles a semantic graph index (`_graph.json`) of the wiki: entities, headings, and keywords mapped directly to file paths and line ranges, so agents can locate specific facts instantly and read only the targeted line range instead of loading a large consolidated document wholesale.

## Workflow: Building the graph

1. Resolve the active wiki root:

   ```bash
   resolution=$("${CLAUDE_PLUGIN_ROOT}/scripts/resolve_wiki.py" --cwd "$(pwd)")
   ```

2. Run the indexer:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/assets/scripts/graphify_wiki.py" --wiki-root "$wiki_path"
   ```

3. Read `$wiki_path/wiki/_graph.json` back and report to the user: total pages indexed, headings compiled, entities mapped, and the count of keywords found (derived from this wiki's own `tags:` vocabulary — different wikis will index different keyword sets).

## What the index does and does not contain

**This index only stores the wiki's outline: heading titles, `[[wikilink]]` entities, and tags.** It does NOT store table rows, individual sentences, or specific facts/numbers — those exist only in the source markdown, never copied into `_graph.json`. Searching the index answers "which section is this topic discussed in," never "what does this specific row/sentence say." If the term you're looking for is a specific fact rather than a heading title, entity name, or tag, it will not be in the index at all — that is not a bug, it is what keeps the index smaller than the pages it describes.

## When to use the graph index (evidence from 9 eval rounds)

A paired grep-vs-index eval (9 rounds, 49 agents, full writeup in `docs/graphify-eval-report.html`
in this repo) found the index is a clear win for one question shape and a clear non-win for two
others. Use this table before reaching for `_graph.json` — it's cheaper to check here than to
re-derive the finding:

| Question shape | Use | Why (evidence) |
|---|---|---|
| Relationship/connection — "what cites X", "what's related to Y", "what else was researched alongside X" | `links{}`/`backlinks{}`, filtered to `type: cites`/`related` | Decisive win: -84% cost, zero accuracy tradeoff, holds even on hard negative traps (Rounds 5, 9) |
| Single literal fact — a number, date, specific claim/sentence | Read the source page directly; index only as an at-most-2-attempt outline hint, never the answer itself | Grep wins even after fixing two real implementation bugs — the index never stores this granularity (Rounds 1-4) |
| General topic candidate-finding — "which pages are about X" | grep by keyword/type/tag | `keywords{}` is provably identical to grep's own output; `entities{}` is stricter but cost more in practice from agent hedging (Round 8) |

## Finding connections between pages (link traversal)

The index also stores page-to-page relationships, separate from the line-level lookups above.
`links` and `backlinks` answer "what connects to what" (page-level); `entities`/`keywords` answer
"where is this mentioned" (line-level) — they don't overlap and don't replace each other.

- **`links`** — a map from page slug to its outgoing edges, split by type:
  ```json
  {"cites": ["reporting-milestones", "prd-ai-insights"], "related": ["reporting-vision-initiative"], "mentions": ["jira-ipsomni-reporting-detail"]}
  ```
  - `cites` / `related` come from that page's own `sources:`/`related:` frontmatter — a
    **deliberate, curated** edge someone chose to record. Treat these as reliable: "page X
    formally cites/relates to page Y."
  - `mentions` is every other `[[wikilink]]` found in the page's body prose. Treat these as
    **weak signal**: "page X's text happens to reference Y" — not a declared dependency. Verify
    against the source before treating a `mentions` hit as load-bearing.
- **`backlinks`** — the inverse: a map from page slug to every page that links to it:
  ```json
  {"reporting-milestones": [{"from": "ai-insights-feature", "type": "cites"}, {"from": "cash-journey-feature", "type": "cites"}]}
  ```
  Filter by `"type"` the same way — `cites`/`related` entries are reliable, `mentions` entries are weak.
  An entry can exist here even if the target slug has no page of its own (a dangling link) — that's
  useful signal (a citation to something that was never written), not a bug to work around.

**Multi-hop is "look up twice," not a separate tool.** There is no path-finding or graph-walk
function — the index is a static file, so tracing a longer connection means chaining the same flat
lookup by hand:
- *Forward chain* ("what does X's citation network reach"): look up `links[X].cites`, then look up
  `links[]` for each of those slugs.
- *Co-citation* ("what else was researched alongside X"): look up `backlinks[X]` (who cites X),
  then look up `links[]` for each of those citers and union their `cites` — this surfaces pages
  that share a source with X even though they never cite X directly, and it's the more useful
  2-hop pattern in practice (this wiki's citation graph is a shallow hub-and-spoke: hub pages list
  every source directly, so "cites of cites" is usually empty — co-citation via backlinks is where
  the real second-hop structure lives).

## Workflow: Querying the graph (agent guidance)

When asked to find information about an entity or keyword inside a large consolidated wiki page:

1. **Do not read the whole file.** Loading a large consolidated page (e.g. a market-landscape digest) into context in full is token-inefficient when only one section is relevant.
2. **Search `_graph.json` first, but only for outline-level terms** — grep it for a short, distinctive fragment of the target heading text, entity slug, or keyword (the wiki's declared `tags:` vocabulary — check `wiki/CLAUDE.md` if unsure what's tagged). Do not grep the index for the literal fact/number/row you're ultimately trying to answer — that text was never indexed. `_graph.json` is pretty-printed and can itself be large (megabytes on a big wiki) — don't `sed`/`Read` broad ranges of it speculatively; grep to the exact matching line(s) first.
3. **Budget at most 2 index search attempts before falling back to the source file.** Attempt 1: the specific term. If that misses, Attempt 2: broaden to the likely section/topic (strip the question down to its general subject — e.g. "Order Recon Report row" → "Track 1" or "Reliability"). If Attempt 2 also misses, or only gets you to a heading rather than the fact itself, stop searching the index — grep or read the source page directly (you likely already know which page from Attempt 1 or 2's partial match, even if the specific line didn't). Continuing to guess index terms past 2 attempts is more expensive than falling back to the source file at that point.
4. **The three top-level structures use different shapes. Use these exact keys — do not guess field names:**

   - **`headings`** — a flat array, one entry per heading in the wiki:
     ```json
     {"text": "Cash over/short", "heading_slugs": [], "path": "wiki/z-report-feature.md",
      "start_line": 80, "end_line": 85, "level": 3, "parent_headings": ["Behavior"]}
     ```
     Title key is **`text`**. Read `path` lines `start_line`–`end_line`.

   - **`entities`** — a map from `[[wikilink]]` slug to a list of occurrences:
     ```json
     {"path": "wiki/ai-insights-feature.md", "containing_heading": "From [[prd-ai-insights]] (2026-05-13)",
      "start_line": 62, "end_line": 66}
     ```
     The heading label here is **`containing_heading`** (the section this occurrence sits under) — deliberately not named `text`, since it's a different thing from `headings[].text` (that array entry's own title). Read `path` lines `start_line`–`end_line` for the occurrence you need.

   - **`keywords`** — a map from keyword string to a list of occurrences:
     ```json
     {"path": "wiki/ai-insights-feature.md", "containing_heading": "Overview", "line": 24}
     ```
     No `start_line`/`end_line` — only a single **`line`**. Read a small window around it (e.g. `line - 2` to `line + 5`).

   - **`links`** — a map from page slug to `{"cites": [...], "related": [...], "mentions": [...]}`,
     each a list of bare slugs (no `[[ ]]` wrapper, no path/line info — this is page-level, not
     line-level). See "Finding connections between pages" above for how to read it.

   - **`backlinks`** — a map from page slug to a list of `{"from": "<slug>", "type": "cites"|"related"|"mentions"}`.
     The inverse of `links`. No path/line info here either.

5. Cite the answer with its precise line number or range. For a `links`/`backlinks` answer (no
   line info by design), cite the page slug and edge type instead (e.g. "X cites Y per its
   `sources:` frontmatter" rather than a line number).
