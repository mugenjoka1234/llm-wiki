#!/usr/bin/env python3
"""Graphify Wiki Indexer — stdlib-only semantic graph compiler for context-wiki.

Compiles a structured, searchable _graph.json mapping entities, headings, and
keywords to line ranges, so agents can grep the index and read a targeted
line range instead of loading a whole large consolidated page.

Keywords are derived from the wiki's OWN tags: frontmatter vocabulary
(collected in a first pass across all pages) — never a hardcoded list, since
this script is shared across wikis of unrelated domains.

Usage:
  python3 scripts/graphify_wiki.py --wiki-root /path/to/wiki
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)\Z", re.DOTALL)
WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")
HEADER_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Return (frontmatter_dict, body_text).

    Handles both inline lists (`key: [a, b]`) and multi-line YAML dash lists
    (`key:` followed by `  - "item"` lines) — the wiki's real pages use the
    latter for `sources:`/`related:`, which a purely single-line parser
    silently returns as an empty string for.
    """
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    fm_text, body = m.group(1), m.group(2)
    fm: dict = {}
    last_key: str | None = None
    for line in fm_text.splitlines():
        line = line.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        stripped = line.lstrip()
        if stripped.startswith("- ") and last_key is not None:
            item = stripped[2:].strip().strip('"').strip("'")
            if isinstance(fm.get(last_key), list):
                fm[last_key].append(item)
            else:
                fm[last_key] = [item]
            continue
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        key = key.strip()
        val = val.strip()
        last_key = key
        if val.startswith("[") and val.endswith("]"):
            items = [item.strip().strip('"').strip("'") for item in val[1:-1].split(",") if item.strip()]
            fm[key] = items
        else:
            fm[key] = val.strip('"').strip("'")
    return fm, body


def _collect_keywords(md_files: list[Path]) -> list[str]:
    """First pass: gather every unique tag across all pages, lowercased.

    This replaces a hardcoded domain-specific keyword list with vocabulary
    the wiki itself already declares — portable to any domain this plugin
    scaffolds a wiki for.
    """
    keywords: set[str] = set()
    for md_file in md_files:
        text = md_file.read_text()
        fm, _ = parse_frontmatter(text)
        tags = fm.get("tags", [])
        if isinstance(tags, str):
            tags = [tags] if tags.strip() else []
        for t in tags:
            t = str(t).strip().lower()
            if t:
                keywords.add(t)
    return sorted(keywords)


def _wikilink_slugs(value, basename_to_slug: dict[str, str]) -> list[str]:
    """Extract wikilink slugs from a frontmatter value: a list of strings each
    shaped like '[[slug]]' (the wiki's own convention for sources:/related:),
    or occasionally a bare slug with no brackets.

    A `[[wikilink]]` names a page by its bare basename (Obsidian convention —
    confirmed against this wiki: of 1,175 wikilinks in the real corpus, only
    one contains a `/`). But `pages{}` keys pages by their full relative-path
    slug, so a page under a subfolder (e.g. `digests/reporting-milestones`)
    would never match its own bare wikilink text. Resolve through
    `basename_to_slug` so `links{}`/`backlinks{}` targets always line up with
    real `pages{}` keys — a link to a page that doesn't exist (dangling)
    correctly stays unresolved, since it has no entry to resolve through.
    """
    items = value if isinstance(value, list) else ([value] if value else [])
    slugs: list[str] = []
    for item in items:
        found = WIKILINK_RE.findall(item)
        for bare in (found if found else [item]):
            slugs.append(basename_to_slug.get(bare, bare))
    return slugs


def build_graph(wiki_root: Path) -> dict:
    """Scan the wiki folder and compile the semantic JSON index."""
    wiki_dir = wiki_root / "wiki"
    if not wiki_dir.is_dir():
        raise FileNotFoundError(f"wiki directory not found under {wiki_root}")

    md_files = sorted(
        f for f in wiki_dir.glob("**/*.md")
        if not f.name.startswith("_") and ".obsidian" not in f.parts
    )
    keywords_list = _collect_keywords(md_files)

    # Map bare basename -> full relative-path slug, so a `[[wikilink]]` (which
    # names a page by basename, per Obsidian convention) resolves to the same
    # slug `pages{}` uses as its key, even when the target lives in a
    # subfolder. Ambiguous basenames (same filename in two folders) are left
    # out on purpose — silently picking one would be a guess, not a fact.
    basename_counts: dict[str, int] = {}
    basename_to_slug: dict[str, str] = {}
    for md_file in md_files:
        rel_path = md_file.relative_to(wiki_dir)
        basename = rel_path.stem
        basename_counts[basename] = basename_counts.get(basename, 0) + 1
        basename_to_slug[basename] = str(rel_path.with_suffix("")).replace("\\", "/")
    for basename, count in basename_counts.items():
        if count > 1:
            del basename_to_slug[basename]

    graph = {
        "metadata": {
            "generated_at": "",
            "total_pages": len(md_files),
            "total_headings": 0,
        },
        "pages": {},
        "headings": [],
        "entities": {},
        "keywords": {},
        "links": {},
        "backlinks": {},
    }

    for md_file in md_files:
        rel_path = md_file.relative_to(wiki_dir)
        slug = str(rel_path.with_suffix("")).replace("\\", "/")
        text = md_file.read_text()

        fm, body = parse_frontmatter(text)
        graph["pages"][slug] = {
            "type": fm.get("type", "stub"),
            "summary": fm.get("summary", ""),
            "sources": fm.get("sources", []) or [],
            "related": fm.get("related", []) or [],
            "path": f"wiki/{rel_path}",
        }

        cites = _wikilink_slugs(fm.get("sources", []), basename_to_slug)
        related_links = _wikilink_slugs(fm.get("related", []), basename_to_slug)
        resolved_mentions = {basename_to_slug.get(wl, wl) for wl in WIKILINK_RE.findall(body)}
        mentions = sorted(resolved_mentions - {slug} - set(cites) - set(related_links))
        graph["links"][slug] = {"cites": cites, "related": related_links, "mentions": mentions}

        lines = text.splitlines()
        headings_stack: list[dict] = []

        for idx, line in enumerate(lines):
            line_num = idx + 1
            h_match = HEADER_RE.match(line)

            if h_match:
                level = len(h_match.group(1))
                heading_text = h_match.group(2).strip()
                graph["metadata"]["total_headings"] += 1
                heading_slugs = WIKILINK_RE.findall(heading_text)

                while headings_stack and headings_stack[-1]["level"] >= level:
                    prev_h = headings_stack.pop()
                    prev_h["end_line"] = line_num - 1
                    graph["headings"].append(prev_h)
                    for hs in prev_h["heading_slugs"]:
                        graph["entities"].setdefault(hs, []).append({
                            "path": f"wiki/{rel_path}",
                            "containing_heading": prev_h["text"],
                            "start_line": prev_h["start_line"],
                            "end_line": prev_h["end_line"],
                        })

                headings_stack.append({
                    "text": heading_text,
                    "heading_slugs": heading_slugs,
                    "path": f"wiki/{rel_path}",
                    "start_line": line_num,
                    "end_line": len(lines),
                    "level": level,
                    "parent_headings": [h["text"] for h in headings_stack],
                })

            lower_line = line.lower()
            current_heading_text = headings_stack[-1]["text"] if headings_stack else ""

            for kw in keywords_list:
                if kw in lower_line:
                    graph["keywords"].setdefault(kw, []).append({
                        "path": f"wiki/{rel_path}",
                        "containing_heading": current_heading_text,
                        "line": line_num,
                    })

        while headings_stack:
            prev_h = headings_stack.pop()
            prev_h["end_line"] = len(lines)
            graph["headings"].append(prev_h)
            for hs in prev_h["heading_slugs"]:
                graph["entities"].setdefault(hs, []).append({
                    "path": f"wiki/{rel_path}",
                    "containing_heading": prev_h["text"],
                    "start_line": prev_h["start_line"],
                    "end_line": prev_h["end_line"],
                })

    for from_slug, edges in graph["links"].items():
        for edge_type, targets in edges.items():
            for target in targets:
                graph["backlinks"].setdefault(target, []).append(
                    {"from": from_slug, "type": edge_type}
                )

    return graph


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Graphify Wiki Compiler")
    parser.add_argument("--wiki-root", type=str, required=True, help="Path to the wiki root directory")
    args = parser.parse_args(argv)

    wiki_root = Path(args.wiki_root)
    graph = build_graph(wiki_root)

    import datetime
    graph["metadata"]["generated_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    output_path = wiki_root / "wiki/_graph.json"
    output_path.write_text(json.dumps(graph, indent=2))
    total_link_edges = sum(len(targets) for edges in graph["links"].values() for targets in edges.values())
    print(f"Graph compiled successfully! Written {len(graph['pages'])} pages, "
          f"{len(graph['entities'])} entities, and {total_link_edges} link edges to {output_path}")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
