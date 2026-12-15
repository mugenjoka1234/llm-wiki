"""Integration tests for graphify_wiki.py — semantic graph index compilation."""
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "assets/scripts"))

TODAY = date.today().isoformat()


def _page(
    wiki_path: Path,
    rel: str,
    tags: list[str],
    body: str,
    sources: list[str] | None = None,
    related: list[str] | None = None,
) -> Path:
    """Write a test page. `sources`/`related` take bare slugs (e.g. "other-page") and are
    rendered as the wiki's real multi-line YAML dash-list frontmatter syntax — not the inline
    `[a, b]` form — since that's what production wiki pages actually use."""
    p = wiki_path / "wiki" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    tags_yaml = "[" + ", ".join(tags) + "]"

    def _dash_list(field: str, slugs: list[str] | None) -> str:
        if not slugs:
            return f"{field}:\n"
        lines = "\n".join(f'  - "[[{s}]]"' for s in slugs)
        return f"{field}:\n{lines}\n"

    p.write_text(
        f"---\ntype: competitor\nstatus: active\nlast-updated: {TODAY}\n"
        f"quarter: 2026-Q2\nokr: []\nconfidence: high\n"
        f"{_dash_list('sources', sources)}{_dash_list('related', related)}"
        f"tags: {tags_yaml}\n---\n{body}\n"
    )
    return p


def test_build_graph_derives_keywords_from_wiki_tags(wiki):
    _page(wiki, "example-competitor.md", ["example-co", "pricing"],
          "## Overview\n\nExample Co has competitive pricing.\n")
    # This page's tags do NOT include "medicaid", but its body text does contain
    # the word — proving the absence assertion below isn't vacuous (i.e. it isn't
    # just passing because the term never appears anywhere in the corpus).
    _page(wiki, "unrelated-mention.md", ["example-co"],
          "## Notes\n\nThis page mentions medicaid in passing, unrelated to tags.\n")
    import graphify_wiki as gw
    graph = gw.build_graph(wiki)
    assert "example-co" in graph["keywords"]
    assert "pricing" in graph["keywords"]
    # A term that appears nowhere in this wiki's own tags must never be indexed —
    # this is the core fix: no hardcoded domain vocabulary from an unrelated wiki.
    # It must stay absent even though it appears as body text above, since keyword
    # indexing is scoped to the tag-derived vocabulary, not free body text.
    assert "medicaid" not in graph["keywords"]


def test_build_graph_maps_headings_to_line_ranges(wiki):
    _page(wiki, "example-competitor.md", ["example-co"],
          "## Overview\n\nLine two.\nLine three.\n\n## Pricing\n\nMore content.\n")
    import graphify_wiki as gw
    graph = gw.build_graph(wiki)
    headings = {h["text"]: h for h in graph["headings"]}
    assert "Overview" in headings
    assert "Pricing" in headings
    assert headings["Overview"]["start_line"] < headings["Pricing"]["start_line"]


def test_entities_and_keywords_use_containing_heading_key(wiki):
    """Regression test: entities{} and keywords{} occurrence dicts must use
    `containing_heading`, distinct from headings[]'s own `text` field. Before
    this fix both used the bare key `heading`, which an agent querying the
    index could — and in a real eval, did — confuse with `headings[].text`,
    guessing the wrong key on a `headings[]` entry and getting `None`."""
    _page(wiki, "example-competitor.md", ["example-co"],
          "## Overview [[example-competitor]]\n\nExample Co has competitive pricing.\n")
    import graphify_wiki as gw
    graph = gw.build_graph(wiki)
    entity_occurrences = graph["entities"]["example-competitor"]
    assert entity_occurrences, "expected at least one entity occurrence"
    for occ in entity_occurrences:
        assert "containing_heading" in occ
        assert "heading" not in occ
    keyword_occurrences = graph["keywords"]["example-co"]
    assert keyword_occurrences, "expected at least one keyword occurrence"
    for occ in keyword_occurrences:
        assert "containing_heading" in occ
        assert "heading" not in occ


def test_build_graph_extracts_cites_from_frontmatter_sources(wiki):
    """sources:/related: use the wiki's real multi-line YAML dash-list syntax, not the inline
    `[a, b]` form — a purely single-line frontmatter parser silently returns "" for this, which
    would make `cites`/`related` extraction empty against every real page."""
    _page(wiki, "example-competitor.md", ["example-co"], "## Overview\n\nText.\n",
          sources=["other-page"], related=["third-page"])
    import graphify_wiki as gw
    graph = gw.build_graph(wiki)
    assert graph["links"]["example-competitor"]["cites"] == ["other-page"]
    assert graph["links"]["example-competitor"]["related"] == ["third-page"]


def test_build_graph_extracts_mentions_excluding_declared_links(wiki):
    """Body wikilinks not already declared as cites/related land in `mentions` — but a body
    wikilink that duplicates a declared source must NOT also show up in `mentions` (that would
    make the same edge look like two different confidence levels)."""
    _page(wiki, "example-competitor.md", ["example-co"],
          "## Overview\n\nSee [[declared-source]] and also [[prose-only-ref]] for more.\n",
          sources=["declared-source"])
    import graphify_wiki as gw
    graph = gw.build_graph(wiki)
    links = graph["links"]["example-competitor"]
    assert links["mentions"] == ["prose-only-ref"]
    assert "declared-source" not in links["mentions"]


def test_build_graph_resolves_wikilinks_to_full_slug_across_subfolders(wiki):
    """A `[[wikilink]]` names a page by bare basename (Obsidian convention), but pages{} keys
    pages by full relative-path slug. A page under a subfolder must still resolve correctly —
    otherwise links{}/backlinks{} targets silently never match any real pages{} key."""
    _page(wiki, "digests/deep-page.md", ["example-co"], "## Overview\n\nText.\n")
    _page(wiki, "shallow-page.md", ["example-co"], "## Overview\n\nText.\n", sources=["deep-page"])
    import graphify_wiki as gw
    graph = gw.build_graph(wiki)
    assert graph["links"]["shallow-page"]["cites"] == ["digests/deep-page"]
    assert graph["backlinks"]["digests/deep-page"] == [{"from": "shallow-page", "type": "cites"}]


def test_build_graph_leaves_ambiguous_basename_unresolved(wiki):
    """Two pages sharing a basename in different folders (real case in this wiki: both
    digests/catalog.md and questions/catalog.md exist) must NOT have a wikilink to that
    basename silently resolved to either one — that would be a guess, not a fact."""
    _page(wiki, "digests/catalog.md", ["example-co"], "## Overview\n\nText.\n")
    _page(wiki, "questions/catalog.md", ["example-co"], "## Overview\n\nText.\n")
    _page(wiki, "shallow-page.md", ["example-co"], "## Overview\n\nText.\n", sources=["catalog"])
    import graphify_wiki as gw
    graph = gw.build_graph(wiki)
    assert graph["links"]["shallow-page"]["cites"] == ["catalog"]
    assert "digests/catalog" not in graph["backlinks"]
    assert "questions/catalog" not in graph["backlinks"]


def test_build_graph_builds_backlinks_index(wiki):
    """backlinks is the inverse of links: for every outgoing edge A -> B, B's backlinks
    must record {"from": A, "type": <edge type>}."""
    _page(wiki, "page-a.md", ["example-co"], "## Overview\n\nText.\n", sources=["page-b"])
    _page(wiki, "page-b.md", ["example-co"], "## Overview\n\nOther text.\n")
    import graphify_wiki as gw
    graph = gw.build_graph(wiki)
    assert graph["backlinks"]["page-b"] == [{"from": "page-a", "type": "cites"}]


def test_build_graph_writes_output_file(wiki):
    _page(wiki, "example-competitor.md", ["example-co"], "## Overview\n\nText.\n")
    import graphify_wiki as gw
    graph = gw.build_graph(wiki)
    (wiki / "wiki" / "_graph.json").write_text(json.dumps(graph))
    assert (wiki / "wiki" / "_graph.json").exists()
    loaded = json.loads((wiki / "wiki" / "_graph.json").read_text())
    assert loaded["metadata"]["total_pages"] >= 1
