---
name: query
description: Answer a question using the wiki's pre-synthesized knowledge. Reads index → finds matching pages → synthesizes answer with [[wikilink]] citations. Use when the user asks "what do we know about X", "tell me about Y", "what's the status of Z", "summarize X", "compare X and Y", "what are our gaps in Z", "what does the wiki say about X", "what cites X", "what's related to Y", "what links to Z", "what else was researched alongside X", or any question that a wiki reader would ask.
---

# query skill

## Preflight

```bash
[ -d "${CLAUDE_PLUGIN_ROOT}/../scripts" ] || { echo "context-wiki plugin scripts not found (is the plugin installed and loaded?)"; exit 1; }
```

## Default posture

Check the wiki **before** answering from training data. If a task involves a named entity, a comparison, or a claim that could be sourced — check first.

False positive (check, find nothing): costs 2 seconds.
False negative (answer from training data when wiki has better research): costs user trust.

## Flow

### 1. Resolve target wiki

Parse `$ARGUMENTS` for an optional `--wiki <path>` flag before the question text.

```bash
# If user passed --wiki /path/to/wiki, use that explicitly
if [[ "$ARGUMENTS" =~ --wiki[[:space:]]+([^[:space:]]+) ]]; then
  explicit_wiki="${BASH_REMATCH[1]}"
  resolution=$("${CLAUDE_PLUGIN_ROOT}/../scripts/resolve_wiki.py" --wiki-path "$explicit_wiki")
  question="${ARGUMENTS/--wiki $explicit_wiki/}"  # strip flag from question
else
  resolution=$("${CLAUDE_PLUGIN_ROOT}/../scripts/resolve_wiki.py" --cwd "$(pwd)")
  question="$ARGUMENTS"
fi
```

Parse JSON. If `source: none`, respond: "No wiki found here. Research first with 'research X' or set up a wiki with 'create a new wiki'." Do NOT auto-scaffold for query — a query implies the wiki already exists.

**Multi-wiki queries:** To query across multiple wikis, invoke this skill once per wiki with `--wiki <path>`, then synthesize the combined answers. Example: `/context-wiki:query --wiki ~/pm-hub/reporting-roadmap/wiki "what do we know about Square's reporting?"` queries specifically the reporting wiki regardless of cwd.

### 2. Read index for orientation

Read `<wiki>/wiki/index.md`. Use the `## All pages` static fallback section if present (non-Obsidian context); otherwise read the full file.

### 3. Relationship questions — check the graph index first

If the question is asking about **page-to-page relationships** rather than page content —
"what cites X", "what references X", "what's related to Y", "what links to Z", "who cites
this", "connections between X and Y", "what else was researched alongside X" — check for a graph
index before falling through to Step 4's grep strategy:

```bash
test -f "$wiki_path/wiki/_graph.json" && echo "graph exists"
```

If `_graph.json` exists:
- Resolve the named page to a `pages{}` key (usually the filename without `.md`; check subfolders
  if a direct top-level match fails — see `graphify-wiki/SKILL.md` for the exact schema).
- "What cites/links to/references X" → look up `backlinks[X]`, filter to `"type": "cites"` (and
  `"related"` if the question is broader than strictly "cites") — that's the reliable answer.
  Mention `"type": "mentions"` hits only as a caveated aside: incidental body-prose
  co-occurrence, not a declared relationship.
- "What does X cite/relate to" → look up `links[X].cites` / `links[X].related` directly.
- "Connections between X and Y" / "what else was researched alongside X" (co-citation): look up
  `backlinks[X]`, then look up `links[]` for each citer found — this is "look up the flat map
  twice," not a new traversal tool.
- If this fully answers the question, skip to Step 7 (synthesize) — no need for Step 4's grep or
  Step 5's page reads unless the question also needs page *content*, not just the relationship.

If `_graph.json` doesn't exist, or the question isn't relationship-shaped, continue to Step 4
unchanged — this step never blocks or errors, it only shortcuts when it clearly applies.

### 5. Identify candidate pages

Use a grep strategy based on the question:

```bash
# By keyword in body
grep -rl "<keyword>" "$wiki_path/wiki/" --include="*.md" | grep -v "/_" | grep -v "/digests/"

# By type (e.g. "compare competitors" → all competitor pages)
grep -rl "^type: competitor" "$wiki_path/wiki/" --include="*.md" | grep -v "/digests/"

# By tag
grep -rl "<tag>" "$wiki_path/wiki/" --include="*.md" | grep -v "/_"
```

Select the top 5 most relevant pages by keyword density + `last-updated` recency.

### 5. Read candidate pages (cap: 15 total)

Read the selected entity pages. If a page's `related:` or `sources:` fields reference additional pages that seem directly relevant, fan out — **ONE HOP ONLY**. Never recursively expand links.

If `$wiki_path/wiki/_graph.json` exists, find that one hop by looking up
`links[candidate_slug].cites` / `.related` directly instead of re-opening each candidate page to
read its frontmatter by eye — same one-hop limit, just a cheaper way to discover it. Fall back to
reading each page's `related:`/`sources:` frontmatter directly when there's no index.

If more than 15 pages seem necessary: stop and tell the user "This query spans the full wiki (~N pages). I'll answer from the top 15 by relevance — let me know if you need a broader sweep."

### 6. Check digests for deeper evidence

If the question needs more than entity-page depth (e.g. "what's the evidence for X", "where does that number come from"), also read the relevant digest(s) from `wiki/digests/`. Limit to 5 digests max per query.

### 7. Synthesize answer

Write the answer directly — do not dispatch a subagent for query. This skill runs in the main session context for speed.

Format rules:
- Every non-obvious claim cites a `[[wikilink]]` to its source page.
- Lead with the direct answer, not context.
- For comparison questions: use a table.
- For status questions: lead with current status, then history.
- For gap questions: lead with the gap, then evidence.
- Keep to 200–400 words unless the question is complex. Dense is better than comprehensive.

### 8. Offer to file back

After answering, offer: "File this as a new wiki page? (y/n — I'll suggest a slug and type.)"

If yes: propose `type: synthesis`, slug like `query-<topic>-<date>`, save to `wiki/digests/`.

### 9. Offer to research further

If the answer required caveats like "I couldn't find data on X in the wiki" or "this was last updated N months ago", offer: "Research this further? I can dispatch a web research session and ingest the findings."

## Decision rules

| User says | Route to |
|---|---|
| "what do we know about X" | This skill (query) |
| "research X" | `/context-wiki:research` |
| "analyze this file" | `/context-wiki:analyze` |
| "is the wiki up to date?" | `/context-wiki:wiki-lint` |
| "summarize all competitors" | This skill OR `/context-wiki:synthesize` if user wants a persistent digest |
| "critique [[page]]" | `/context-wiki:critique` |

## Error handling

- No matching pages: "Nothing in the wiki matches that query yet. Want me to research it?"
- Wiki empty (only index/overview): "The wiki exists but has no entity pages yet. Research first."
