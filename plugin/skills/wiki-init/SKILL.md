---
name: wiki-init
description: Scaffold a new context wiki in the current directory. For full project setup (wiki + docs_path + factory home) prefer the factory-init skill, which delegates here. Invoke directly when the user says "initialize a wiki", "scaffold a wiki", or on Gemini CLI, where wiki-init is the supported setup path (factory-init surfaces there but is unsupported).
---

# wiki-init skill

Scaffold a new wiki in a `<cwd>/<basename>-wiki/` container with all templates, agents, lint script, git init, and registry registration. The container folder auto-derives as `<cwd-basename>-wiki` (no prompt); the domain *label* auto-derives from the cwd basename.

## Preflight

Verify the plugin is loaded:

```bash
[ -d "${CLAUDE_PLUGIN_ROOT}/scripts" ] || { echo "context-wiki plugin scripts not found (is the plugin installed and loaded?)"; exit 1; }
```

## Pre-checks (run BEFORE asking the user any questions)

1. Check if cwd is already a wiki: run `${CLAUDE_PLUGIN_ROOT}/scripts/resolve_wiki.py --cwd "$(pwd)"`. If source is `cwd`, abort: "A wiki already exists at the current directory."

2. Walk up parent directories to `$HOME` (or `/`, whichever comes first). If ANY ancestor contains a `CLAUDE.md` with `## Purpose`, abort: "You are inside an existing wiki at `<ancestor>`. Nested wikis are not supported."

```bash
dir="$(pwd)"
while [ "$dir" != "/" ] && [ "$dir" != "$HOME" ]; do
    dir="$(dirname "$dir")"
    if [ -f "$dir/CLAUDE.md" ] && grep -q "^## Purpose" "$dir/CLAUDE.md" 2>/dev/null; then
        echo "Nested wiki detected at $dir"
        exit 1
    fi
done
```

## Pause-and-ask

The wiki container folder auto-derives as `<cwd>/<basename>-wiki/` — do not ask for it. The domain *label* (used only for display and `{{DOMAIN}}` substitution) auto-derives from the cwd basename. Prompt the user for three answers:

1. **Purpose** — 1-2 sentences. Example: "Competitive intel and market research for product work."
2. **Entity types** — offer the 9 defaults and ask if they want to customize: `competitor, initiative, jtbd, feature, segment, experiment, metric, decision, source` (plus `synthesis` which is reserved for index/overview/glossary/people/_health). Customization: add or remove entries from this list.
3. **Section-naming conventions** — offer the defaults and ask if they want to customize: `Strengths / Weaknesses` (for competitors), `Trade-offs accepted` (for decisions), `Pain points` (for JTBDs/segments), `Caveats & limitations` (for metrics).

Confirm all answers before proceeding.

## Scaffold

1. Derive the label and set the folder, then create the new wiki directory tree at `<cwd>/<basename>-wiki/`:

```bash
domain="$(basename "$(pwd)")"   # label — flows into {{DOMAIN}}
wiki_root="${domain}-wiki"      # container folder, e.g. <cwd>/ai-grid-wiki/ — auto-derived, no prompt

mkdir -p "$wiki_root"/{raw/{assets/screenshots,snapshots,_ingest,_scrubbed},wiki/{log,_pii,_drafts,_archive,digests,questions},_templates,docs,scripts/tests}
touch "$wiki_root"/raw/assets/screenshots/.gitkeep
touch "$wiki_root"/raw/snapshots/.gitkeep
touch "$wiki_root"/raw/{_ingest,_scrubbed}/.gitkeep
touch "$wiki_root"/wiki/{_drafts,_archive,digests}/.gitkeep
```

2. Copy all entity templates (currently 15 files — entity types, `index.md`/`overview.md`, `question.md`/`session.md`, and the stub templates wiki-ingest uses for un-typed pages):

```bash
cp "${CLAUDE_PLUGIN_ROOT}/assets/entity-templates/"*.md "$wiki_root/_templates/"
```

3. Copy the bundled scripts:

```bash
cp "${CLAUDE_PLUGIN_ROOT}/assets/scripts/lint.py" "$wiki_root/scripts/lint.py"
cp "${CLAUDE_PLUGIN_ROOT}/assets/scripts/capture_snapshots.py" "$wiki_root/scripts/capture_snapshots.py"
cp "${CLAUDE_PLUGIN_ROOT}/assets/scripts/graphify_wiki.py" "$wiki_root/scripts/graphify_wiki.py"
```

4. Substitute placeholders using Python (handles multi-line values; sed cannot):

```bash
today=$(date +%Y-%m-%d)
# Format entity_types as bullet list
entity_types_formatted=$(printf -- "- %s\n" "${entity_types[@]}")
# section_names_formatted defaults to proven conventions
section_names_formatted="- **Strengths / Weaknesses** — pros/cons (competitors). Do not use \"Pros/Cons\".
- **Trade-offs accepted** — what was given up (decisions). Do not use \"Costs\".
- **Pain points** — user-side difficulties (JTBDs, segments). Do not use \"Friction points\".
- **Caveats & limitations** — metric definition/data quality issues. Distinct from weaknesses.
- **Status** — lifecycle progress (initiatives, features, experiments)."

export domain purpose entity_types_formatted section_names_formatted today

for tmpl_basename in CLAUDE.md README.md schema-decisions.md; do
    case "$tmpl_basename" in
        CLAUDE.md)          src="${CLAUDE_PLUGIN_ROOT}/assets/claude-md-template.md" ;;
        README.md)          src="${CLAUDE_PLUGIN_ROOT}/assets/readme-template.md" ;;
        schema-decisions.md) src="${CLAUDE_PLUGIN_ROOT}/assets/schema-decisions-template.md" ;;
    esac
    # schema-decisions.md goes under docs/
    if [ "$tmpl_basename" = "schema-decisions.md" ]; then
        dst="$wiki_root/docs/$tmpl_basename"
    else
        dst="$wiki_root/$tmpl_basename"
    fi
    _SRC="$src" _DST="$dst" python3 -c "
import os
src = os.environ['_SRC']
dst = os.environ['_DST']
subs = {
    '{{DOMAIN}}':         os.environ.get('domain', ''),
    '{{PURPOSE}}':        os.environ.get('purpose', ''),
    '{{ENTITY_TYPES}}':   os.environ.get('entity_types_formatted', ''),
    '{{SECTION_NAMES}}':  os.environ.get('section_names_formatted', ''),
    '{{DATE}}':           os.environ.get('today', ''),
}
text = open(src).read()
for k, v in subs.items():
    text = text.replace(k, v)
with open(dst, 'w') as f:
    f.write(text)
" || { echo "substitution failed for $tmpl_basename"; exit 1; }
done
unset _SRC _DST

cp "${CLAUDE_PLUGIN_ROOT}/assets/gitignore-template.txt" "$wiki_root/.gitignore"

# Write schema.yaml — machine-readable entity type declarations
python3 -c "
import os
domain = os.environ.get('domain', '')
types = os.environ.get('entity_types_formatted', '').strip()
lines = ['domain: ' + domain, 'entity_types:']
for t in types.splitlines():
    t = t.strip().lstrip('- ').strip()
    if t:
        lines.append('  - ' + t)
print('\n'.join(lines))
" > "$wiki_root/schema.yaml" || echo "schema.yaml generation failed, continuing"
```

5. Write initial wiki skeleton files. Follow the patterns from the entity templates for each file's shape.

   Files to create: `wiki/index.md`, `wiki/overview.md`, `wiki/glossary.md`, `wiki/people.md`, `wiki/_health.md`, `wiki/_pii/README.md`, `raw/MANIFEST.md`.

   **`wiki/index.md` and `wiki/overview.md` have real templates — start from
   them, don't author freehand.** Copy `_templates/index.md` and
   `_templates/overview.md` (already present in `$wiki_root/_templates/` from
   step 2) into place, then fill in the placeholder title and replace the
   `TBD` frontmatter fields with real values the same way the log file does
   (`last-updated`/`as-of`: `${today}`; `quarter`: `${quarter}`; `confidence:
   high` — see "Confidence values" below):

   ```bash
   cp "$wiki_root/_templates/index.md"    "$wiki_root/wiki/index.md"
   cp "$wiki_root/_templates/overview.md" "$wiki_root/wiki/overview.md"
   # then edit both: replace the {{...}} title placeholder and the TBD
   # frontmatter fields (last-updated, as-of, quarter, confidence) with real
   # values, and fill overview.md's "## Current theses" with real content.
   # lint only enforces this once the wiki has its first entity page — but
   # fill it in now anyway rather than leaving a placeholder to trip on later.
   ```

   `index.md`'s body already carries the `<!-- AUTO-GENERATED by lint.py -->`
   marker pair — leave it in place; `lint.py` fills the block between the
   markers on its first run (§Start here + §Agent Catalog) and preserves
   everything else in the file.

   **Log file (required frontmatter — lint validates every .md under wiki/):**

   ```bash
   quarter=$(date +%Y-Q$(( ($(date +%-m) - 1) / 3 + 1 )))
   cat > "$wiki_root/wiki/log/${quarter}.md" << EOF
   ---
   type: synthesis
   status: active
   last-updated: ${today}
   as-of: ${today}
   quarter: ${quarter}
   okr: []
   confidence: high
   sources: []
   related: []
   tags: [log]
   ---
   # Log — ${quarter}

   ## [${today} 00:00] scaffold — wiki initialized | touched: [] | ${domain} wiki created via context-wiki plugin
   EOF
   ```

   **Why the frontmatter is required:** `lint.py` validates every `.md` under `wiki/` that doesn't start with `_`. Log files live at `wiki/log/` (no underscore prefix), so they are linted. Without frontmatter, the first `lint.py` run after scaffold fails with schema errors — requiring a manual fix. Writing it at scaffold time means `lint.py` exits 0 on a fresh wiki.

   **Confidence values:** skeleton synthesis pages (index, overview, glossary,
   people, log) set `confidence: high` explicitly — they are navigational, not
   claims. Entity pages copied from `_templates/` ship `confidence: TBD`, which
   lint rejects until the author declares a real value (same forcing pattern as
   `last-updated: TBD`). Never bulk-replace TBD with a default.

   **These stubs carry the FULL required-fields schema** (the same one
   `lint.py`'s `REQUIRED_FIELDS` enforces on every `.md` under `wiki/`), not
   just the four visible above the fold in the log file — `lint.py`
   regenerates both catalogs' content on every run, but it does not relax the
   schema check for the pre-regenerated stub, so a stub missing `quarter`,
   `okr`, `confidence`, `sources`, `related`, or `tags` fails the *first*
   lint run with SCHEMA ERRORS (exit 2) even though it self-heals on the
   second run. Match this frontmatter shape exactly — it's what `lint.py`
   itself writes when it regenerates these files:

   ```bash
   # Initialize digests/catalog.md stub (lint.py regenerates on first run)
   cat > "$wiki_root/wiki/digests/catalog.md" << EOF
   ---
   type: synthesis
   status: active
   last-updated: ${today}
   as-of: ${today}
   quarter: ${quarter}
   okr: []
   confidence: high
   sources: []
   related: []
   tags: []
   ---
   # Digest Catalog

   Auto-generated by lint.py. Run \`python3 scripts/lint.py\` to populate.
   EOF

   # Initialize questions/catalog.md stub
   cat > "$wiki_root/wiki/questions/catalog.md" << EOF
   ---
   type: synthesis
   status: active
   last-updated: ${today}
   as-of: ${today}
   quarter: ${quarter}
   okr: []
   confidence: high
   sources: []
   related: []
   tags: []
   ---
   # Questions Catalog

   Auto-generated by lint.py. Run \`python3 scripts/lint.py\` to populate.
   EOF
   ```

5b. **Set up Obsidian automatically** (zero manual configuration).

First, check if Obsidian is installed:

```bash
if ls /Applications/Obsidian.app &>/dev/null; then
    obsidian_installed=true
else
    obsidian_installed=false
fi
```

If installed, ask the user: "Obsidian is installed. Set up the vault automatically? (y/n) — I'll configure settings and open it for you. (Dataview you'll install yourself from Obsidian's Community plugins, so no code is downloaded on your behalf.)"

On yes, run the full setup:

```bash
abs_path="$(cd "$wiki_root" && pwd)"

# Step 1: Copy Obsidian settings files
mkdir -p "$wiki_root/.obsidian"
cp "${CLAUDE_PLUGIN_ROOT}/assets/obsidian-config/app.json"               "$wiki_root/.obsidian/app.json"
cp "${CLAUDE_PLUGIN_ROOT}/assets/obsidian-config/community-plugins.json" "$wiki_root/.obsidian/community-plugins.json"
cp "${CLAUDE_PLUGIN_ROOT}/assets/obsidian-config/core-plugins.json"      "$wiki_root/.obsidian/core-plugins.json"
cp "${CLAUDE_PLUGIN_ROOT}/assets/obsidian-config/hotkeys.json"           "$wiki_root/.obsidian/hotkeys.json"

# Step 2: Dataview is NOT downloaded by this skill. Tell the user to install
# it themselves via Obsidian Settings -> Community plugins -> Browse ->
# Dataview, then enable it. The copied community-plugins.json already lists
# it as enabled, so it activates once installed.
echo "Note: install the Dataview community plugin in Obsidian (Settings -> Community plugins) to enable the wiki's Dataview queries."

# Step 3: Register the new folder as an Obsidian vault, THEN open it.
# `obsidian://open?path=` only resolves folders Obsidian already knows about
# (entries in obsidian.json). A brand-new folder has no entry, so opening it
# straight away fails with "Vault not found". Add the registration first.
obsidian_json="$HOME/Library/Application Support/obsidian/obsidian.json"
if [ -f "$obsidian_json" ]; then
    python3 - "$obsidian_json" "$abs_path" << 'PY'
import json, secrets, sys, time
cfg_path, vault_path = sys.argv[1], sys.argv[2]
with open(cfg_path) as f:
    cfg = json.load(f)
vaults = cfg.setdefault("vaults", {})
if not any(v.get("path") == vault_path for v in vaults.values()):
    vaults[secrets.token_hex(8)] = {
        "path": vault_path,
        "ts": int(time.time() * 1000),
        "open": True,
    }
    with open(cfg_path, "w") as f:
        json.dump(cfg, f, indent=2)
    print("registered vault:", vault_path)
else:
    print("vault already registered:", vault_path)
PY
    open "obsidian://open?path=$(python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1]))" "$abs_path")"
    echo "Obsidian opening — click 'Trust author and enable plugins' if prompted."
else
    # Obsidian has never been launched, so there is no config to register into.
    echo "Obsidian is installed but has never been opened. Launch it once, then"
    echo "open this vault with: Open folder as vault → $abs_path"
fi
```

If Obsidian is NOT installed, tell the user:
"Obsidian not found. Install it with `brew install --cask obsidian`, then open Obsidian → 'Open folder as vault' → select `$abs_path`."

6. **Verify the fresh scaffold lints clean (belt and braces).** Run lint once,
   before committing anything, so a schema mistake never enters the wiki's
   history:

   ```bash
   python3 "$wiki_root/scripts/lint.py" --wiki-root "$wiki_root"
   ```

   Expected: `OK: N pages, no issues.` and exit 0. If it exits non-zero, this
   is a scaffold bug (a stub is missing a required field) — fix the stub in
   this SKILL and re-scaffold; do not paper over it by just re-running lint a
   second time.

7. Initialize git and commit:

```bash
cd "$wiki_root"
git init -b main
git add .
git commit -m "scaffold: $domain wiki (via context-wiki plugin)"
cd ..
```

8. Register in registry:

```bash
abs_path="$(cd "$wiki_root" && pwd)"
registry="${CLAUDE_PLUGIN_DATA:-.}/registry.txt"
mkdir -p "$(dirname "$registry")"
echo "${abs_path}|${domain}|${today}|${today}" >> "$registry"
```

## Optional: Register as child of a parent wiki

If called with `--parent <parent-path>` flag:

1. Validate parent path is a registered wiki (run `resolve_wiki.py --wiki-path "<parent-path>"`; abort if source is `none`).

2. Run the link subcommand:
   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/resolve_wiki.py" link "$(pwd)/$wiki_root" "<parent-path>"
   ```

3. Create the subdomains directory in the child wiki:
   ```bash
   mkdir -p "$wiki_root/wiki/subdomains"
   touch "$wiki_root/wiki/subdomains/.gitkeep"
   ```

4. Add a `## Sub-domains` section to `$wiki_root/wiki/index.md`:
   ```markdown
   ## Sub-domains
   | Sub-wiki | Domain | Last ingested | Top entities |
   |---|---|---|---|
   | *(no child wikis yet)* | | | |
   ```

5. Report: "Linked as child of <parent-domain>."

## Report

**Standalone only — skip this entire section when chained from factory-init**
(factory-init continues with docs_path, team selection, and ingest, and writes
the final report itself). When wiki-init was invoked directly, tell the user:

- Wiki created at `<abs-path>`
- Next steps: `cd <basename>-wiki` then start using `/context-wiki:research <topic>`, `/context-wiki:analyze <file>`, etc.

## Error handling

- FC-1 (no wiki + registry empty) via another skill: offer to scaffold.
- FC-10 (nested wiki): abort with remediation.
- FC-13 (CLAUDE_PLUGIN_ROOT not set): abort.
- If any scaffold step fails, report the error with specific remediation.
