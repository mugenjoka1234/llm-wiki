#!/usr/bin/env python3
"""Team-YAML subset parser and team-resolution operations for AI Factory teams.

Consumes the factory home registered via resolve_wiki.py (register-factory-home)
and resolves a team's YAML manifest (teams/<name>.yaml) against the personas
present in agents/ under that home.

YAML subset contract (hand-rolled, stdlib only — no PyYAML on this machine):
  - Top-level `key: value` scalars (quoted or bare; matching quotes stripped).
  - A `members:` block whose items start with `- agent:` (2-space indent) and
    continue with indented `key: value` lines belonging to that item.
  - `#` comment lines and blank lines are ignored.
  - Unknown top-level blocks (a `key:` line with no inline value, followed by
    indented lines) are skipped without error.
  - Values are split on the FIRST `: ` only, so a quoted value may itself
    contain colons (e.g. `invocation: "on-demand — only when: needed"`).

Usage:
  team_ops.py resolve-team <name> [--wiki-root W]
      Resolve a team's members; JSON on stdout. Exit 0 on success (including
      partial — missing members are data, not an error). Exit 2 when the
      factory home is absent/missing or the team file does not exist; a
      JSON error with a hint is printed to stdout in that case too.
      --wiki-root W: layered resolution — each member resolves
      `<W>/personas/<agent>.md` first (the project layer), falling back to
      `<factory-home>/agents/<agent>.md` (the factory layer). Every resolved
      member dict gains `"layer": "project"|"factory"`; a project-layer hit
      also gains `"project": "<W-basename>"` and, when the copy's
      provenance frontmatter shows the base has since changed, a
      `"drift_notice"` string. An UNREADABLE project copy (exists but e.g.
      permission-denied) never crashes the resolve: that member degrades
      to the factory layer with a `"layer_warning"` string (or to
      `missing` when the factory base is also absent). Omitting
      --wiki-root is byte-identical to today's factory-only behavior
      (only the `"layer": "factory"` key is new on every member).
  team_ops.py resolve-persona <slug> [--wiki-root W]
      Resolve a single persona by slug with the same project-over-factory
      precedence as resolve-team (used by /team's solo invocation, which
      previously hand-rolled a factory-only path check). JSON `{"file":
      ..., "layer": ...}` on stdout (+ `"project"`/`"drift_notice"`/
      `"layer_warning"` under the same conditions as resolve-team above).
      Exit 0 on a hit, exit 2 when the factory home is absent/missing or
      the slug resolves in neither layer.
  team_ops.py validate-persona <path> [--project NAME]
      Validate a persona file's frontmatter/anchors; JSON on stdout. Exit 0
      when ok, 1 when there are errors, 2 when the path isn't a file.
      --project NAME exempts that exact registry-basename from the denylist
      for this call only (a project-layer persona copy mentions its own
      project by design); every other denylisted name still refuses.
  team_ops.py upgrade-persona <path> [--description TEXT]
      Idempotently add a missing description / fence Immutable Anchors;
      JSON on stdout. Exit 0, or 2 when the path isn't a file.
  team_ops.py assemble-context --wiki-root <path> --persona <path>
      Assemble a budgeted per-persona context manifest (orientation files +
      self-authored prior positions); JSON on stdout. Exit 0, or 2 when the
      wiki root or persona path is unreadable.
  team_ops.py ack-fork <copy-path>
      Acknowledge a project-copy persona's drift from its base: recompute
      the base's current sha256 (resolved via the copy's `base-slug`
      frontmatter against the registered factory home) and rewrite the
      copy's `base-hash:` frontmatter line — ONLY that line — to the new
      value, atomically (tmp+rename). JSON `{"acked": true, "base_hash":
      <new hex digest>}` on stdout. Exit 2 when the copy's frontmatter has
      no `base-slug`, when `<home>/agents/<base-slug>.md` doesn't exist,
      or when no factory home is registered (same register-factory-home
      hint as resolve-team).
      PROVENANCE LINE-FORMAT CONTRACT (for whatever writes project
      copies): `base-slug:`, `forked:`, and `base-hash:` must each be a
      single physical frontmatter line with a plain (or plainly quoted)
      scalar value — no YAML block-scalar folding (`>-`/`|`), no
      multi-line continuation. ack-fork's surgical rewrite matches the
      `base-hash:` value on its one line; a folded/multi-line value would
      make the rewrite silently no-op.
  team_ops.py anchors-unchanged <original> <edited>
      Verify the fenced Immutable Anchors survived an edit: byte-identical
      content, well-formed marker structure, and unchanged section location
      (nearest preceding heading) per fence pair; JSON on stdout. This is
      the deterministic backstop /improve calls after every edit — exit 0
      when unchanged (ok), exit 1 when changed/malformed (not ok), exit 2
      when either path is unreadable. These exit codes are the /improve
      skill's branch points; keep them exact.
  team_ops.py list-copies <slug>
      Fan-out routing lookup (distinct from resolve-team/resolve-persona's
      single-project precedence): scan EVERY registered wiki (registry
      entries that `is_wiki`) for `<wiki>/personas/*.md` files whose
      `base-slug` frontmatter equals <slug>. JSON {"copies": [{"wiki":
      <registered path>, "path": <resolved copy path>, "forked": <date or
      null>, "drifted": <bool or null>}, ...]} on stdout (empty list is
      valid — no error). "drifted" is a hash comparison (True/False) when
      the copy's base-hash AND the factory home's base file are both
      available, else null. An unreadable persona file is SKIPPED, never a
      crash, optionally counted in a "skipped" int (present only when > 0).
      Exit 0 always; read-only, never touches file contents.
  team_ops.py search-candidates --query "<terms>" [--division D]
                                 [--source starter|catalog|references|all]
      Rank staffing candidates across the starter roster
      (assets/starter-roster/, may not exist yet), the vendored
      agency-agents catalog (assets/agency-agents/, division = first
      directory component), and a factory home's references/** pool
      (recursive, frontmatter files only; requires a resolvable factory
      home). JSON {"results": [{name, source, division, description, path,
      score}, ...]} on stdout, plus "suggestions": [<catalog division
      names>] when results is empty. Exit 0 always, except exit 2 when
      --source references is requested and no factory home is resolvable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

try:
    from scripts import resolve_wiki
except ImportError:  # pragma: no cover - bare-script invocation
    sys.path.insert(0, str(Path(__file__).parent))
    import resolve_wiki


class TeamError(Exception):
    """Raised when a team manifest cannot be resolved (e.g. file not found)."""


_TOP_LEVEL_KEYS = ("id", "name", "purpose", "project")


def _unquote(s: str) -> str:
    """Strip surrounding whitespace and one matching pair of quotes."""
    v = s.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
        v = v[1:-1]
    return v


def parse_team_yaml(text: str) -> dict:
    """Parse the team-YAML subset described in the module docstring.

    Returns a dict with keys `id, name, purpose, project` (str, when present)
    and `members` (list of dicts with keys `agent, role, model, effort,
    invocation, note` — absent keys are simply omitted from each dict).
    """
    result: dict = {"members": []}
    in_members = False
    skip_block = False
    current_member: dict | None = None

    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))

        if skip_block:
            if indent == 0:
                skip_block = False
                # fall through: this line ends the skipped block
            else:
                continue

        if in_members:
            if stripped.startswith("- "):
                item_line = stripped[2:]
                k, sep, v = item_line.partition(": ")
                if sep and k == "agent":
                    current_member = {"agent": _unquote(v)}
                    result["members"].append(current_member)
                continue
            if current_member is not None and indent >= 4:
                k, sep, v = stripped.partition(": ")
                if sep:
                    current_member[k] = _unquote(v)
                continue
            # Any other line (indent 0 or 2, not a new item) ends the block.
            in_members = False
            current_member = None
            # fall through to top-level handling for this line

        if stripped == "members:":
            in_members = True
            current_member = None
            continue

        k, sep, v = stripped.partition(": ")
        if not sep:
            # Top-level `key:` with no inline value — an unknown block header
            # (e.g. a list block we don't model). Skip its indented children.
            skip_block = True
            continue
        if k in _TOP_LEVEL_KEYS:
            result[k] = _unquote(v)
        # Other top-level scalar keys (framework, orchestration,
        # performance_rating, tasks_completed, last_used, notes, ...) are
        # part of the real team-file schema but outside this subset's
        # contract — ignored silently.

    return result


def resolve_team(home: Path, team_name: str, wiki_root: Path | None = None) -> dict:
    """Resolve `<home>/teams/<team_name>.yaml` against personas, layered.

    When `wiki_root` is given, each member resolves `<wiki_root>/personas/
    <agent>.md` first (the project layer — a full-file supersession by
    slug, never a merge); otherwise (or when no project copy exists) it
    falls back to `<home>/agents/<agent>.md` (the factory layer). Omitting
    `wiki_root` (the default, `None`) is byte-identical to today's
    factory-only behavior except every resolved member additionally carries
    `"layer": "factory"`.

    Returns {"team": <meta>, "members": [...resolved...], "missing": [...]}.
    Members whose persona file is missing from BOTH layers are DATA (listed
    in "missing"), not an error — only a nonexistent team file raises
    TeamError. Each resolved member dict gains:
      - `"layer"`: `"project"` or `"factory"`.
      - `"project"` (project layer only): the wiki root's basename,
        VERBATIM as derived from the path (`Path(wiki_root).resolve().name`)
        — so a caller can pass it straight back as `validate-persona
        --project <this value>` without re-deriving it itself.
      - `"drift_notice"` (project layer only, and only when it fires): see
        `_drift_notice`.
      - `"layer_warning"` (only when an unreadable project copy forced a
        fallback to the factory layer): see `_resolve_persona_path`. One
        unreadable copy degrades that member, never crashes the resolve.
    """
    team_file = home / "teams" / f"{team_name}.yaml"
    if not team_file.is_file():
        raise TeamError(f"team file not found: {team_file}")

    parsed = parse_team_yaml(team_file.read_text())
    members = parsed.pop("members")
    meta = parsed

    resolved: list[dict] = []
    missing: list[dict] = []
    for member in members:
        agent = member.get("agent")
        hit = _resolve_persona_path(home, agent, wiki_root)
        if hit is None:
            missing.append({"agent": agent, "role": member.get("role")})
            continue
        persona_file, layer, layer_warning = hit
        entry = dict(member)
        entry["file"] = str(persona_file)
        entry["layer"] = layer
        if layer_warning:
            entry["layer_warning"] = layer_warning
        if layer == "project":
            entry["project"] = Path(wiki_root).resolve().name
            notice = _drift_notice(persona_file, home)
            if notice:
                entry["drift_notice"] = notice
        resolved.append(entry)

    return {"team": meta, "members": resolved, "missing": missing}


# --- Layered persona resolution (--wiki-root precedence, layer, drift) ------
#
# A project-level persona COPY at `<wiki_root>/personas/<slug>.md` supersedes
# the factory-home persona of the same slug whenever a team (or solo
# invocation) runs in that project — full-file supersession, never a merge.
# `_resolve_persona_path` is the single precedence rule both `resolve_team`
# and `resolve_persona` (the solo-lookup machinery) share.

def _resolve_persona_path(home: Path, agent: str, wiki_root: Path | None
                           ) -> tuple[Path, str, str | None] | None:
    """Resolve one persona slug against the project layer (if `wiki_root` is
    given) first, falling back to the factory layer. Returns `(path, layer,
    layer_warning)`, or None when the slug resolves in NEITHER layer.

    `layer_warning` is None on both normal paths. An UNREADABLE project
    copy — the file exists but can't be read, e.g. permission-denied;
    probed with a real read, since `is_file()` alone can't detect it —
    must never crash a whole team resolve on account of one bad file: it
    degrades to the factory layer with `layer_warning` set ("project copy
    unreadable (<err>) — fell back to factory"), or to a None return
    (reported as missing by the callers) when the factory base is also
    absent."""
    layer_warning: str | None = None
    if wiki_root is not None:
        project_file = Path(wiki_root) / "personas" / f"{agent}.md"
        if project_file.is_file():
            try:
                project_file.read_text()  # readability probe
                return project_file, "project", None
            except OSError as exc:
                layer_warning = (f"project copy unreadable ({exc}) — "
                                 f"fell back to factory")
    factory_file = home / "agents" / f"{agent}.md"
    if factory_file.is_file():
        return factory_file, "factory", layer_warning
    return None


def _layer_for_path(persona_file: Path, wiki_root: Path | None) -> str:
    """`"project"` when `persona_file` resolves under `<wiki_root>/personas/`,
    else `"factory"`. Used by `assemble_context`, which receives an
    already-resolved persona path rather than re-deriving precedence."""
    if wiki_root is not None:
        personas_dir = (Path(wiki_root) / "personas").resolve()
        try:
            persona_file.resolve().relative_to(personas_dir)
            return "project"
        except ValueError:
            pass
    return "factory"


def _drift_notice(persona_file: Path, home: Path) -> str | None:
    """Spawn-time drift-notice backstop for a project-layer persona copy.

    Reads the copy's provenance frontmatter (`base-slug:`, `base-hash:` —
    via `_frontmatter`, fine for these plain scalars) and compares the
    CURRENT sha256 of `<home>/agents/<base-slug>.md`'s bytes against the
    recorded `base-hash`. Fires (returns the notice string) only when
    `base-hash` is present AND the base file exists AND the hashes differ.
    Any missing piece — no `base-slug`, no `base-hash`, or the named base
    file no longer exists — returns None SILENTLY: this is a best-effort
    backstop, never an error path. That includes unreadable files (OSError
    on the copy's frontmatter read or the base's byte read): silent None,
    never a crash out of a team resolve.
    """
    try:
        fm = _frontmatter(persona_file)
    except OSError:
        return None
    base_slug = fm.get("base-slug")
    base_hash = fm.get("base-hash")
    if not base_slug or not base_hash:
        return None
    base_file = home / "agents" / f"{base_slug}.md"
    if not base_file.is_file():
        return None
    try:
        current_hash = hashlib.sha256(base_file.read_bytes()).hexdigest()
    except OSError:
        return None
    if current_hash == base_hash:
        return None
    return (f"base {base_slug} has changed since this copy forked — "
            f"review the copy or run ack-fork")


def resolve_persona(home: Path, slug: str, wiki_root: Path | None = None) -> dict | None:
    """Resolve a single persona by slug with the same project-over-factory
    precedence as `resolve_team` (one member, not a whole team-YAML roster) —
    the machinery contract behind `/team`'s solo invocation, which
    previously hand-rolled a factory-only `ls` + path check directly in the
    SKILL.

    Returns `{"file": <str>, "layer": "project"|"factory"}` (+ `"project"`,
    `"drift_notice"`, and `"layer_warning"` under the same conditions as
    `resolve_team`'s member dicts — see its docstring) on a hit, or None
    when `slug` resolves in NEITHER layer.
    """
    hit = _resolve_persona_path(home, slug, wiki_root)
    if hit is None:
        return None
    persona_file, layer, layer_warning = hit
    result: dict = {"file": str(persona_file), "layer": layer}
    if layer_warning:
        result["layer_warning"] = layer_warning
    if layer == "project":
        result["project"] = Path(wiki_root).resolve().name
        notice = _drift_notice(persona_file, home)
        if notice:
            result["drift_notice"] = notice
    return result


# --- list-copies: routing lookup across registered wikis --------------------
#
# `list_copies` is a deterministic FAN-OUT lookup, distinct from
# `resolve_team`/`resolve_persona`'s single-project precedence resolution:
# given a base persona's slug, find EVERY project-copy across EVERY
# registered wiki that forked from it — the routing lookup /improve uses to
# offer "propose to base / this copy / both" when editing a persona that has
# copies elsewhere. Never touches file contents (read-only), never raises.

def _copy_drifted(fm: dict, home: Path) -> bool | None:
    """Tri-state drift comparison for one project-copy's already-parsed
    frontmatter dict: True/False (hash comparison) when BOTH a recorded
    `base-hash` AND `<home>/agents/<base-slug>.md` are available, else None
    ("fields unavailable" is reported as missing DATA, not as "not
    drifted"). Mirrors `_drift_notice`'s same AND-gated availability check
    (base-hash present AND base file exists) but returns a bool instead of
    a notice string — list-copies reports drift as structured data for a
    caller to branch on, not prose. Any OSError reading the base file's
    bytes (e.g. permission-denied) also degrades to None, never a crash."""
    base_slug = fm.get("base-slug")
    base_hash = fm.get("base-hash")
    if not base_slug or not base_hash:
        return None
    base_file = home / "agents" / f"{base_slug}.md"
    if not base_file.is_file():
        return None
    try:
        current_hash = hashlib.sha256(base_file.read_bytes()).hexdigest()
    except OSError:
        return None
    return current_hash != base_hash


def list_copies(slug: str, home: Path) -> dict:
    """Scan every registered wiki for project-copy personas whose `base-
    slug` frontmatter matches `slug`.

    Reads the registry via `resolve_wiki.load_registry` (the established
    `_default_registry_path()` pattern shared with `build_denylist`) and
    keeps only entries that `is_wiki` — a registry entry whose path has
    moved or been deleted simply fails `is_wiki` (which itself never
    raises: see its own PermissionError/OSError guard) and is silently
    excluded, the same posture `_search_pool` takes toward a missing pool
    root. For each surviving wiki, globs `<wiki>/personas/*.md` (a wiki
    with no `personas/` dir contributes nothing, not an error) and reads
    each file's frontmatter via `_frontmatter`; a copy whose `base-slug`
    doesn't equal `slug` is skipped silently (not an error, not counted).

    Robustness (Task 4's lesson: one bad file must never crash a whole
    scan): an UNREADABLE persona file — `_frontmatter`'s `path.read_text()`
    raises OSError, e.g. permission-denied — is SKIPPED, counted in the
    returned `"skipped"` int (included in the result only when > 0; this is
    distinct from the silently-excluded gone/non-wiki registry entries
    above, which are ordinary filtering, not failures).

    Each surviving copy contributes {"wiki": <registry entry's path string,
    verbatim>, "path": <resolved copy path str>, "forked": <fm.get
    ("forked") or None>, "drifted": <bool | None, via `_copy_drifted`>}.

    Returns {"copies": [...]} (empty list is a valid, non-error result)
    [+ "skipped": N when > 0]. Exit 0 always at the CLI layer — this
    function never raises and never writes anything.
    """
    reg_path = resolve_wiki._default_registry_path()
    entries = resolve_wiki.load_registry(reg_path)

    copies: list[dict] = []
    skipped = 0
    for entry in entries:
        wiki_path = Path(entry["path"])
        if not resolve_wiki.is_wiki(wiki_path):
            continue
        personas_dir = wiki_path / "personas"
        if not personas_dir.is_dir():
            continue
        for persona_file in sorted(personas_dir.glob("*.md")):
            try:
                fm = _frontmatter(persona_file)
            except OSError:
                skipped += 1
                continue
            if fm.get("base-slug") != slug:
                continue
            copies.append({
                "wiki": entry["path"],
                "path": str(persona_file.resolve()),
                "forked": fm.get("forked") or None,
                "drifted": _copy_drifted(fm, home),
            })

    result: dict = {"copies": copies}
    if skipped:
        result["skipped"] = skipped
    return result


# --- Persona validation + idempotent lazy upgrade ---------------------------
#
# Frontmatter `description:` parsing mirrors
# scripts/tests/test_agent_descriptions.py::_description exactly (same two
# regexes) so the 600-char budget means the same thing in both places.

_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---", re.DOTALL)
_DESCRIPTION_RE = re.compile(
    r"^description:\s*(.*?)(?=^[a-zA-Z_-]+:|\Z)", re.MULTILINE | re.DOTALL)

DESCRIPTION_CHAR_BUDGET = 600
IMMUTABLE_HEADING = "## Immutable Anchors"
IMMUTABLE_BEGIN = "<!-- IMMUTABLE:BEGIN -->"
IMMUTABLE_END = "<!-- IMMUTABLE:END -->"
_MIN_DENYLIST_NAME_LEN = 4


def _frontmatter_description(text: str) -> str | None:
    """Extract and unquote the frontmatter `description:` value.

    Returns None when the frontmatter block, the `description:` key, or its
    value is missing/empty. Double-quoted values are unescaped
    (`\\"` -> `"`, `\\\\` -> `\\`) — the inverse of what upgrade_persona
    writes, so an inserted description round-trips intact.
    """
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return None
    dm = _DESCRIPTION_RE.search(m.group(1))
    if not dm:
        return None
    raw = dm.group(1).strip()
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        value = re.sub(r'\\(["\\])', r"\1", raw[1:-1])
    else:
        value = _unquote(raw)
    return value or None


def validate_persona(path: Path, denylist: list[str], project: str | None = None) -> dict:
    """Validate a persona file's frontmatter, citation anchor, and denylist.

    Returns {"ok": bool, "errors": [...], "warnings": [...]}.

    Errors (refusal-grade): missing/empty `description:`; description over
    DESCRIPTION_CHAR_BUDGET chars; no CITATION_STANDARD anchor anywhere in
    the file; a denylist name found as a case-insensitive substring anywhere
    in the file (frontmatter or body).

    Warnings: description not starting with "Use when"; no
    "## Immutable Anchors" heading; the heading is present but not yet
    fenced with the IMMUTABLE markers.

    `project`: when given, that EXACT name is removed from the effective
    denylist for this call only — nothing else changes. This is the
    own-name exemption for a project-layer persona copy, which mentions its
    own project by design; every other denylisted name still refuses. Name
    semantics match `build_denylist`'s registry-derived names: the registry
    entry's basename (`Path(entry["path"]).name`), not the raw registered
    path. `project=None` (the default) is byte-identical to today's
    behavior — `build_denylist` itself is untouched.
    """
    text = path.read_text()
    errors: list[str] = []
    warnings: list[str] = []

    description = _frontmatter_description(text)
    if not description:
        errors.append("missing description")
    else:
        if len(description) > DESCRIPTION_CHAR_BUDGET:
            errors.append(
                f"description exceeds {DESCRIPTION_CHAR_BUDGET} chars "
                f"({len(description)})")
        if not description.startswith("Use when"):
            warnings.append('description does not start with "Use when"')

    if "CITATION_STANDARD" not in text:
        errors.append("missing citation anchor (CITATION_STANDARD)")

    effective_denylist = denylist if project is None \
        else [name for name in denylist if name != project]

    lower_text = text.lower()
    for name in effective_denylist:
        if name.lower() in lower_text:
            errors.append(f"denylist: {name}")

    if IMMUTABLE_HEADING not in text:
        warnings.append('missing "## Immutable Anchors" heading')
    elif IMMUTABLE_BEGIN not in text or IMMUTABLE_END not in text:
        warnings.append("anchors not yet fenced")

    return {"ok": not errors, "errors": errors, "warnings": warnings}


# --- worker report block: the schema-enforced /team reporting contract (Tier 3) ---
REPORT_BEGIN = "<!-- REPORT:BEGIN -->"
REPORT_END = "<!-- REPORT:END -->"
REPORT_REQUIRED_FIELDS = (
    "bottom_line", "scope", "found", "why", "call",
    "confidence", "confidence_basis", "dissent",
)
REPORT_CONFIDENCE_VALUES = ("high", "medium", "low")
REPORT_BOTTOM_LINE_MAX = 500
REPORT_FIELD_MAX = 1500

_REPORT_FENCE_RE = re.compile(
    re.escape(REPORT_BEGIN) + r"(.*?)" + re.escape(REPORT_END), re.DOTALL)
_REPORT_FIELD_RE = re.compile(r"^\s*([a-z_]+)\s*:\s*(.*?)\s*$")


def parse_report_block(text: str) -> dict | None:
    """Extract the fenced worker-report block into a {field: value} dict.

    Returns None when no `REPORT:BEGIN`/`REPORT:END` fence is present. Each
    field is one physical line, `key: value`; one surrounding pair of matching
    quotes is stripped. A later duplicate key wins (last line wins), mirroring
    a plain re-declaration. Lines that are not `key: value` (blank lines,
    stray prose) are ignored, so the block tolerates light formatting.
    """
    m = _REPORT_FENCE_RE.search(text)
    if m is None:
        return None
    fields: dict[str, str] = {}
    for line in m.group(1).splitlines():
        fm = _REPORT_FIELD_RE.match(line)
        if fm is not None:
            fields[fm.group(1)] = _unquote(fm.group(2))
    return fields


def validate_report(path: Path) -> dict:
    """Validate a worker's fenced report block against the reporting contract.

    Returns {"ok": bool, "errors": [...], "fields": {...}}.

    Errors (refusal-grade): no REPORT fence at all; any required field missing
    or empty; `confidence` outside {high, medium, low}; `bottom_line` over
    REPORT_BOTTOM_LINE_MAX chars; any other field over REPORT_FIELD_MAX chars.
    The gate is the orchestrator's, not this function's: a non-ok result tells
    the caller to re-dispatch that one worker, exactly as validate_persona's
    non-ok result blocks a spawn.
    """
    text = path.read_text()
    fields = parse_report_block(text)
    if fields is None:
        return {
            "ok": False, "fields": {},
            "errors": [f"missing REPORT block (expected {REPORT_BEGIN} … {REPORT_END})"],
        }

    errors: list[str] = []
    for key in REPORT_REQUIRED_FIELDS:
        if key not in fields:
            errors.append(f"missing field: {key}")
        elif not fields[key].strip():
            errors.append(f"empty field: {key}")

    confidence = fields.get("confidence", "").strip().lower()
    if confidence and confidence not in REPORT_CONFIDENCE_VALUES:
        errors.append(
            "confidence must be one of high/medium/low "
            f"(got '{fields['confidence']}')")

    bottom_line = fields.get("bottom_line", "")
    if len(bottom_line) > REPORT_BOTTOM_LINE_MAX:
        errors.append(
            f"bottom_line exceeds {REPORT_BOTTOM_LINE_MAX} chars ({len(bottom_line)})")
    for key in REPORT_REQUIRED_FIELDS:
        if key == "bottom_line":
            continue
        value = fields.get(key, "")
        if len(value) > REPORT_FIELD_MAX:
            errors.append(f"{key} exceeds {REPORT_FIELD_MAX} chars ({len(value)})")

    return {"ok": not errors, "errors": errors, "fields": fields}


_MARKDOWN_HEADING_RE = re.compile(r"^#{1,6} .*", re.MULTILINE)


def _anchor_heading(text: str, pos: int) -> tuple[str, int]:
    """The nearest markdown heading line (`^#{1,6} ...`) starting before
    `pos`, plus its occurrence ordinal: which occurrence of that SAME heading
    text it is, counted 1-based from the top of the file. `("", 0)` when no
    heading precedes `pos`.

    The ordinal is what defeats a byte-identical duplicate heading planted
    elsewhere — heading text alone would compare equal, but a fence moved
    under the second occurrence of the same text carries a different
    ordinal.
    """
    headings = [m.group(0) for m in _MARKDOWN_HEADING_RE.finditer(text, 0, pos)]
    if not headings:
        return ("", 0)
    nearest = headings[-1]
    return (nearest, headings.count(nearest))


def _heading_occurrences(text: str, heading: str) -> int:
    """How many markdown heading LINES in `text` are exactly `heading`."""
    return sum(1 for m in _MARKDOWN_HEADING_RE.finditer(text)
               if m.group(0) == heading)


def _extract_anchor_pairs(text: str) -> list[tuple[str, int, str]] | None:
    """Return `(anchor_heading, heading_ordinal, fenced_content)` for each
    IMMUTABLE:BEGIN/END pair in `text`, in document order — or None when the
    markers are structurally malformed.

    Balance invariant: walked left-to-right, the markers must strictly
    alternate BEGIN -> END starting with BEGIN and ending with END. Any
    violation — an orphan BEGIN with no END, an END before its BEGIN, a
    nested BEGIN inside an open fence — returns None instead of silently
    dropping the unmatched marker (a purely local pair-scan would let an
    orphan BEGIN smuggle unfenced text past the guard).

    `(anchor_heading, heading_ordinal)` is the nearest markdown heading line
    preceding the pair's BEGIN marker plus which occurrence of that heading
    text it is (see `_anchor_heading`) — together they pin each fence to its
    specific section, not just to any section that happens to share the
    heading text.
    """
    events: list[tuple[int, str, int]] = []
    for m in re.finditer(re.escape(IMMUTABLE_BEGIN), text):
        events.append((m.start(), "begin", m.end()))
    for m in re.finditer(re.escape(IMMUTABLE_END), text):
        events.append((m.start(), "end", m.end()))
    events.sort()

    pairs: list[tuple[str, int, str]] = []
    open_begin: tuple[int, int] | None = None  # (start, content-start) of open BEGIN
    for start, kind, end in events:
        if kind == "begin":
            if open_begin is not None:  # nested BEGIN
                return None
            open_begin = (start, end)
        else:
            if open_begin is None:  # END before any BEGIN
                return None
            begin_start, content_start = open_begin
            heading, ordinal = _anchor_heading(text, begin_start)
            pairs.append((heading, ordinal, text[content_start:start]))
            open_begin = None
    if open_begin is not None:  # dangling BEGIN
        return None
    return pairs


def anchors_unchanged(original: Path, edited: Path) -> dict:
    """Deterministic /improve guard: verify fenced Immutable Anchors survived
    an edit untouched — bytes, fence structure, and section location.

    Checks, in order (first failure wins); returns {"ok": bool,
    "reason": str|None}:

    1. Balance invariant, per file: BEGIN/END markers must strictly
       alternate BEGIN -> END (no orphan BEGIN, no END-first, no nested
       BEGIN). Violation -> reason "malformed fence markers in original" /
       "malformed fence markers in edited" (edited is only checked once the
       original is well-formed).
    2. Presence: ORIGINAL with zero pairs -> exactly "original has no fenced
       anchors" (an unfenced persona must be lazily upgraded via
       `upgrade_persona` before /improve may touch it). EDITED with zero
       pairs -> exactly "edited file removed the fence".
    3. Pair count must match (some-but-not-all fences added/removed).
    4. Heading-anchored pairwise compare, in document order: each pair's
       (nearest preceding markdown heading, heading-occurrence ordinal,
       fenced content) must be byte-equal. Content drift -> "fenced anchor
       pair {i} content changed"; identical bytes relocated under a
       different section heading -> "fence pair {i} moved (heading
       changed)"; identical bytes relocated under a byte-identical
       DUPLICATE of the same heading text (a planted second occurrence) ->
       "fence pair {i} moved (heading occurrence changed)".
    5. No new occurrences of any pair's anchor heading text in the edited
       file: a planted duplicate of an anchor heading is refused even when
       the fence itself has not moved -> "duplicate anchor heading added".

    What this guard does NOT protect: prose inserted or rewritten OUTSIDE
    the fences — even immediately adjacent to a fence or within the same
    section — passes. Catching adversarial edits to unfenced text is the
    human diff review's job; this guard protects fenced bytes, fence
    structure, and fence location-by-section only.
    """
    original_text = original.read_text()
    original_pairs = _extract_anchor_pairs(original_text)
    if original_pairs is None:
        return {"ok": False, "reason": "malformed fence markers in original"}
    if not original_pairs:
        return {"ok": False, "reason": "original has no fenced anchors"}

    edited_text = edited.read_text()
    edited_pairs = _extract_anchor_pairs(edited_text)
    if edited_pairs is None:
        return {"ok": False, "reason": "malformed fence markers in edited"}
    if not edited_pairs:
        return {"ok": False, "reason": "edited file removed the fence"}

    if len(original_pairs) != len(edited_pairs):
        return {"ok": False,
                "reason": (f"fenced anchor count changed ({len(original_pairs)} -> "
                           f"{len(edited_pairs)})")}

    for i, ((orig_heading, orig_ordinal, orig_content),
            (edit_heading, edit_ordinal, edit_content)) \
            in enumerate(zip(original_pairs, edited_pairs)):
        if orig_content != edit_content:
            return {"ok": False, "reason": f"fenced anchor pair {i} content changed"}
        if orig_heading != edit_heading:
            return {"ok": False, "reason": f"fence pair {i} moved (heading changed)"}
        if orig_ordinal != edit_ordinal:
            return {"ok": False,
                    "reason": f"fence pair {i} moved (heading occurrence changed)"}

    for heading in {h for h, _, _ in original_pairs if h}:
        if _heading_occurrences(edited_text, heading) \
                > _heading_occurrences(original_text, heading):
            return {"ok": False, "reason": "duplicate anchor heading added"}

    return {"ok": True, "reason": None}


def build_denylist(home: Path) -> list[str]:
    """Build the denylist of project names personas must not mention.

    Sources (combined, deduped, order-preserving):
      - registry.txt: the first `|`-field (the registered wiki's absolute
        path) of each non-`!`-prefixed line, via resolve_wiki's own registry
        reader (`_default_registry_path()` + `load_registry()` — no
        path-discovery logic re-implemented here). The path's final
        component is taken as the project name (the raw field is an
        absolute path, not a bare slug; see task-2-report.md for why).
      - <home>/instructions/project-names.txt, if present: one name per
        line; blank lines and `#`-comment lines are ignored.
    Names shorter than 4 chars are dropped (avoids absurd substring hits,
    e.g. "ai", "go").
    """
    names: list[str] = []

    reg_path = resolve_wiki._default_registry_path()
    for entry in resolve_wiki.load_registry(reg_path):
        name = Path(entry["path"]).name
        if name:
            names.append(name)

    names_file = home / "instructions" / "project-names.txt"
    if names_file.is_file():
        for line in names_file.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            names.append(line)

    deduped = list(dict.fromkeys(names))
    return [n for n in deduped if len(n) >= _MIN_DENYLIST_NAME_LEN]


def _atomic_write(path: Path, text: str) -> None:
    """Atomic tmp+rename write, mirroring resolve_wiki.py's _write_registry."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)  # atomic


class AckForkError(Exception):
    """Raised when `ack_fork` cannot proceed: the copy's frontmatter has no
    `base-slug`, or the base persona it names no longer exists."""


_BASE_HASH_LINE_RE = re.compile(r'^(base-hash:[ \t]*)(.*)$', re.MULTILINE)


def _rewrite_base_hash_line(text: str, new_hash: str) -> tuple[str, bool]:
    """Rewrite ONLY the frontmatter `base-hash:` value line to `new_hash`,
    preserving whatever quote style the line already used (unquoted, or
    wrapped in the same quote character) and leaving every other byte of
    `text` untouched. The search is confined to the frontmatter block (via
    `_FRONTMATTER_RE`) so a coincidental `base-hash:`-looking line in the
    persona's body is never touched. Returns `(new_text, replaced)` —
    `replaced` is False when there is no frontmatter block or no
    `base-hash:` line in it; `ack_fork` only calls this after confirming
    `base-slug`/`base-hash` are readable via `_frontmatter`, so that
    branch is not expected to fire in practice, but this fails soft
    (no write) rather than silently corrupting the file."""
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return text, False

    def _sub(match: re.Match) -> str:
        prefix, old_val = match.group(1), match.group(2).strip()
        if len(old_val) >= 2 and old_val[0] == old_val[-1] and old_val[0] in ('"', "'"):
            quote = old_val[0]
            return f"{prefix}{quote}{new_hash}{quote}"
        return f"{prefix}{new_hash}"

    fm_block = m.group(1)
    new_fm_block, count = _BASE_HASH_LINE_RE.subn(_sub, fm_block, count=1)
    if count == 0:
        return text, False
    return text[:m.start(1)] + new_fm_block + text[m.end(1):], True


def ack_fork(copy_path: Path, home: Path) -> dict:
    """Acknowledge a project-copy persona's drift from its base: recompute
    the base's current hash and rewrite the copy's recorded `base-hash` to
    match — "deliberately forked" going forward, per the spec's
    spawn-time-drift-notice design. Re-resolving the copy afterward (via
    `resolve_team`/`resolve_persona`) no longer fires `_drift_notice`.

    Reads the copy's `base-slug` frontmatter (via `_frontmatter`), resolves
    it against `<home>/agents/<base-slug>.md`, hashes that file's CURRENT
    bytes (sha256), and rewrites ONLY the copy's `base-hash:` line
    (`_rewrite_base_hash_line`), atomically (tmp+rename via
    `_atomic_write`) — no-op write when the recomputed hash is already the
    line's value is still performed (idempotent re-ack is harmless; this
    function does not special-case "already matches" the way
    `upgrade_persona` special-cases "nothing to change").

    Returns `{"acked": True, "base_hash": <new hex digest>}`.

    Raises `AckForkError` — the CLI turns this into exit 2 — when:
      - the copy's frontmatter has no `base-slug`.
      - `<home>/agents/<base-slug>.md` does not exist.
    """
    text = copy_path.read_text()
    fm = _frontmatter(copy_path)
    base_slug = fm.get("base-slug")
    if not base_slug:
        raise AckForkError(f"copy has no base-slug: {copy_path}")

    base_file = home / "agents" / f"{base_slug}.md"
    if not base_file.is_file():
        raise AckForkError(f"base persona not found: {base_file}")

    new_hash = hashlib.sha256(base_file.read_bytes()).hexdigest()
    new_text, replaced = _rewrite_base_hash_line(text, new_hash)
    if replaced:
        _atomic_write(copy_path, new_text)
    return {"acked": True, "base_hash": new_hash}


def upgrade_persona(path: Path, description: str | None) -> dict:
    """Idempotently upgrade a persona file: add a missing description, fence
    the Immutable Anchors section. Atomic write (tmp+rename); no-op (no
    write at all) when nothing changes.

    Returns {"changed": bool, "added_description": bool, "fenced": bool}.
    """
    original = path.read_text()
    lines = original.split("\n")
    added_description = False

    if description and _frontmatter_description(original) is None \
            and lines and lines[0].strip() == "---":
        fm_close_idx = None
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                fm_close_idx = i
                break
        if fm_close_idx is not None:
            role_idx = name_idx = None
            for i in range(1, fm_close_idx):
                key = lines[i].split(":", 1)[0].strip()
                if key == "role" and role_idx is None:
                    role_idx = i
                elif key == "name" and name_idx is None:
                    name_idx = i
            insert_after = role_idx if role_idx is not None else name_idx
            if insert_after is not None:
                # Escape for a YAML double-quoted scalar: backslashes first,
                # then double quotes (unescaped by _frontmatter_description).
                escaped = description.replace("\\", "\\\\").replace('"', '\\"')
                lines.insert(insert_after + 1, f'description: "{escaped}"')
                added_description = True

    text = "\n".join(lines)
    fenced = False
    if IMMUTABLE_BEGIN not in text and IMMUTABLE_END not in text:
        lines = text.split("\n")
        heading_idx = None
        for i, line in enumerate(lines):
            if line.strip().startswith(IMMUTABLE_HEADING):
                heading_idx = i
                break
        if heading_idx is not None:
            end_idx = len(lines)
            for j in range(heading_idx + 1, len(lines)):
                if lines[j].startswith("## "):
                    end_idx = j
                    break
            lines.insert(end_idx, IMMUTABLE_END)
            lines.insert(heading_idx + 1, IMMUTABLE_BEGIN)
            fenced = True
        text = "\n".join(lines)

    changed = added_description or fenced
    if changed:
        _atomic_write(path, text)

    return {"changed": changed, "added_description": added_description, "fenced": fenced}


# --- Budgeted context assembly ----------------------------------------------
#
# `assemble_context` reads wiki-page frontmatter (Phase 2 conventions:
# `type:`, `author:` list, `tags:` list, `last-updated:`, `summary:`) and
# builds a per-persona manifest: orientation reading (index + overview + up
# to ORIENTATION_FOCUS_PAGES focus-tag pages) plus up to
# PRIOR_POSITIONS_LIMIT self-authored prior positions. `_frontmatter` is a
# small hand-rolled reader kept local to this module — it must NOT import
# `scripts/lint.py`, which ships into wikis and is not an importable
# library from here.

ORIENTATION_FOCUS_PAGES = 5
PRIOR_POSITIONS_LIMIT = 10

_FRONTMATTER_BLOCK_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.DOTALL)
_DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_POSITION_LINE_RE = re.compile(r"^-\s+\*\*(.+?)\*\*:\s*.*$")
_POSITION_HEADING = {"decision": "## Positions", "session": "## Work units"}
_NO_POSITION_PREFIX = "(no self-authored position recorded) "


def _frontmatter(path: Path) -> dict:
    """Parse a wiki/persona page's frontmatter block.

    Handles the subset this module needs: `key: value` scalars (quotes
    stripped), `key: [a, b]` / `key: []` inline lists, and multi-line
    `key:` blocks followed by indented `- item` lines. Not a general YAML
    parser — matches the hand-rolled frontmatter convention shared by wiki
    pages and persona files. Returns {} when there is no frontmatter block.

    LIMITATION — no multi-line SCALAR continuation: only `- item` list
    blocks continue across lines. A folded/literal block scalar
    (`key: >-` / `key: |`) comes back as the literal indicator string
    (e.g. `'>-'`), NOT the continuation text, and an unindicated wrapped
    scalar loses its continuation lines. In particular, `description:`
    (which may span lines in persona frontmatter) must be read via
    `_frontmatter_description`, which handles continuation correctly —
    never via this helper.
    """
    text = path.read_text()
    m = _FRONTMATTER_BLOCK_RE.match(text)
    if not m:
        return {}

    fm: dict = {}
    lines = m.group(1).splitlines()
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        key, sep, val = stripped.partition(":")
        if not sep:
            i += 1
            continue
        key = key.strip()
        val = val.strip()

        if val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            fm[key] = [] if not inner else [_unquote(p.strip()) for p in inner.split(",")]
            i += 1
            continue

        if val == "":
            items: list = []
            j = i + 1
            while j < len(lines) and lines[j].strip().startswith("- ") \
                    and (lines[j].startswith(" ") or lines[j].startswith("\t")):
                items.append(_unquote(lines[j].strip()[2:].strip()))
                j += 1
            if items:
                fm[key] = items
                i = j
                continue
            fm[key] = ""
            i += 1
            continue

        fm[key] = _unquote(val)
        i += 1

    return fm


def _date_from_filename(name: str) -> str:
    """Extract a leading YYYY-MM-DD date prefix from a filename, or ''."""
    m = _DATE_PREFIX_RE.match(name)
    return m.group(1) if m else ""


_VALID_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _recency_key(date_val: str) -> tuple[int, str]:
    """Sort key for newest-first ordering (use with reverse=True).

    Valid YYYY-MM-DD dates sort by recency; malformed or missing dates
    (e.g. the template placeholder `TBD`, which would otherwise sort FIRST
    under a plain reversed string sort because 'T' > '2' in ASCII) sort
    LAST deliberately.
    """
    if _VALID_DATE_RE.match(date_val):
        return (1, date_val)
    return (0, "")


def _section_lines(text: str, heading: str) -> list[str]:
    """Return the lines between an exact `## Heading` line and the next
    `## ` heading (or EOF). Empty list if the heading isn't found."""
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.strip() == heading:
            start = i + 1
            break
    if start is None:
        return []
    end = len(lines)
    for j in range(start, len(lines)):
        if lines[j].startswith("## "):
            end = j
            break
    return lines[start:end]


def _self_authored_position_line(text: str, heading: str, persona_name: str) -> str | None:
    """Find the `- **<persona_name>**: ...` line (case-insensitive on the
    name) within the given section heading's body. Returns the line
    verbatim (stripped of surrounding whitespace only), or None."""
    for line in _section_lines(text, heading):
        stripped = line.strip()
        m = _POSITION_LINE_RE.match(stripped)
        if m and m.group(1).strip().lower() == persona_name.lower():
            return stripped
    return None


def assemble_context(home: Path, wiki_root: Path, persona_file: Path) -> dict:
    """Assemble a budgeted per-persona context manifest.

    `home` is accepted for signature parity with the other team_ops entry
    points (resolve_team, build_denylist) and reserved for future use — it
    is not consulted here; `wiki_root` (the project root containing a
    `wiki/` directory) and `persona_file` are self-sufficient.

    Returns:
      {"persona": <abs path str>,
       "orientation": [<abs path str>, ...],   # index, overview, focus pages
       "prior_positions": [{"page": "[[slug]]", "date": "YYYY-MM-DD",
                             "type": "decision"|"session",
                             "position": "<self-authored line or flagged
                                           summary fallback>"}, ...],
       "budget": {"focus_pages": ORIENTATION_FOCUS_PAGES,
                  "prior_positions": PRIOR_POSITIONS_LIMIT},
       "warnings": [...],   # e.g. missing index.md/overview.md; never fails
       "layer": "project"|"factory"}  # derived from persona_file's path
                                       # prefix: under `wiki_root/personas/`
                                       # -> project, else factory. No
                                       # signature change — the caller
                                       # already resolved persona_file (via
                                       # resolve_team/resolve_persona) before
                                       # calling assemble_context, so the
                                       # SAME wiki_root argument already
                                       # accepted here is reused to derive
                                       # the layer rather than re-resolving.

    Focus-tag pages: persona frontmatter `domain:` list (may be absent, in
    which case there are no focus pages) intersected case-insensitively
    with each candidate page's `tags:`. Candidates are non-synthesis pages
    directly under `wiki/` (top level only — skip `_`-prefixed files and
    `catalog` pages); sorted by `last-updated` descending, capped at
    ORIENTATION_FOCUS_PAGES.

    Prior positions: `type: decision` or `type: session` pages anywhere
    under `wiki/` whose `author:` list contains the persona's frontmatter
    `name:` (case-insensitive); sorted by `last-updated` (falling back to
    a YYYY-MM-DD filename prefix) descending, capped at
    PRIOR_POSITIONS_LIMIT. `position` is the self-authored
    `- **<Name>**: ...` line from `## Positions` (decision) or
    `## Work units` (session); when no such line exists, `position` falls
    back to the page's `summary:` prefixed with
    "(no self-authored position recorded) " rather than silently
    paraphrasing the missing self-authored content.

    Both recency sorts use `_recency_key`: malformed/non-YYYY-MM-DD
    `last-updated` values (e.g. the template placeholder `TBD`) sort LAST,
    not first by ASCII accident.
    """
    persona_fm = _frontmatter(persona_file)
    persona_name = persona_fm.get("name", "")
    domain_tags = {t.lower() for t in persona_fm.get("domain", [])}

    warnings: list[str] = []
    orientation: list[str] = []
    wiki_dir = wiki_root / "wiki"

    index_path = wiki_dir / "index.md"
    if index_path.is_file():
        orientation.append(str(index_path.resolve()))
    else:
        warnings.append(f"missing {index_path}")

    overview_path = wiki_dir / "overview.md"
    if overview_path.is_file():
        orientation.append(str(overview_path.resolve()))
    else:
        warnings.append(f"missing {overview_path}")

    if domain_tags and wiki_dir.is_dir():
        focus_candidates: list[tuple[str, str]] = []
        for p in sorted(wiki_dir.iterdir()):
            if not p.is_file() or p.suffix != ".md":
                continue
            if p.name.startswith("_") or p.stem == "catalog":
                continue
            fm = _frontmatter(p)
            if fm.get("type") == "synthesis":
                continue
            tags = {t.lower() for t in fm.get("tags", [])}
            if not (tags & domain_tags):
                continue
            focus_candidates.append((fm.get("last-updated", ""), str(p.resolve())))
        focus_candidates.sort(key=lambda item: _recency_key(item[0]), reverse=True)
        orientation.extend(path for _, path in focus_candidates[:ORIENTATION_FOCUS_PAGES])

    prior_candidates: list[dict] = []
    if wiki_dir.is_dir():
        for p in sorted(wiki_dir.rglob("*.md")):
            fm = _frontmatter(p)
            page_type = fm.get("type")
            heading = _POSITION_HEADING.get(page_type)
            if heading is None:
                continue
            authors = [a.lower() for a in fm.get("author", [])]
            if not persona_name or persona_name.lower() not in authors:
                continue

            date_val = fm.get("last-updated") or _date_from_filename(p.name)
            line = _self_authored_position_line(p.read_text(), heading, persona_name)
            if line is None:
                position = _NO_POSITION_PREFIX + fm.get("summary", "")
            else:
                position = line

            prior_candidates.append({
                "_sort_key": date_val or "",
                "page": f"[[{p.stem}]]",
                "date": date_val,
                "type": page_type,
                "position": position,
            })

    prior_candidates.sort(key=lambda c: _recency_key(c["_sort_key"]), reverse=True)
    prior_positions = [
        {k: v for k, v in c.items() if k != "_sort_key"}
        for c in prior_candidates[:PRIOR_POSITIONS_LIMIT]
    ]

    return {
        "persona": str(persona_file.resolve()),
        "orientation": orientation,
        "prior_positions": prior_positions,
        "budget": {"focus_pages": ORIENTATION_FOCUS_PAGES,
                   "prior_positions": PRIOR_POSITIONS_LIMIT},
        "warnings": warnings,
        "layer": _layer_for_path(persona_file, wiki_root),
    }


# --- Candidate search across starter/catalog/references pools --------------
#
# search_candidates ranks candidate persona files for staffing across three
# pools: the starter roster (assets/starter-roster/ — Plan 3 content, may
# not exist yet), the vendored agency-agents catalog (assets/agency-agents/,
# division = first directory component under the catalog root), and a
# factory home's references/** pool (user-curated, recursive, frontmatter
# files only). Scoring is deliberately simple and deterministic:
# case-insensitive UNIQUE-term overlap (query terms are case-folded and
# deduped — repeating a term never inflates a score) matched at word
# boundaries (\b-anchored, so "manage" does not hit "manager" and "the"
# does not hit "theater"; whole-word, no stemming) against name +
# description (+ `domain:` tags where present — starter/references
# personas in full factory format carry `domain:`; the vendored catalog
# does not). Stopword floor: terms shorter than _MIN_SEARCH_TERM_LEN chars
# are dropped from scoring entirely. Ties break starter > references >
# catalog (the user's own curated pools outrank the generic catalog), then
# name.
#
# Catalog frontmatter is NOT factory format (no `domain:`, no fenced
# anchors) — only `name:`/`description:` are guaranteed. `description:` is
# read via `_frontmatter_description` + `_unfold_block_scalar`, never the
# generic `_frontmatter` reader above: `_frontmatter` cannot follow a
# folded/literal block scalar (`description: >-` / `description: |`) at
# all (see its docstring), and `_frontmatter_description` follows the
# continuation but returns the raw indicator + newline-separated lines —
# `_unfold_block_scalar` strips the indicator and joins the continuation
# into one searchable line. The live vendored catalog happens to use
# single-line descriptions today, but nothing guarantees that survives a
# future re-sync, so every source reads description the robust way.

_SOURCE_PRIORITY = {"starter": 0, "references": 1, "catalog": 2}
SEARCH_SOURCES = ("starter", "catalog", "references")
_MIN_SEARCH_TERM_LEN = 3  # stopword floor: shorter query terms never score
_BLOCK_SCALAR_INDICATOR_RE = re.compile(r"^[>|][+-]?[ \t]*\n")


def _unfold_block_scalar(value: str) -> str:
    """Flatten a YAML block-scalar `description:` value into one line.

    `_frontmatter_description` hands back a block scalar as the raw
    indicator line plus its indented continuation (e.g.
    ``'>-\\n  first line\\n  second line'``). Strip the indicator and join
    the continuation lines with single spaces (folded semantics; literal
    `|` scalars are flattened the same way — for search/display purposes
    the line breaks carry no meaning). Values that don't start with a
    block-scalar indicator are returned unchanged."""
    if not _BLOCK_SCALAR_INDICATOR_RE.match(value):
        return value
    lines = (ln.strip() for ln in value.split("\n")[1:])
    return " ".join(ln for ln in lines if ln)


def _plugin_root() -> Path:
    """The plugin/ directory, derived from this file's own location — the
    CLAUDE_PLUGIN_ROOT-equivalent lookup that works whether or not the
    plugin is actually installed via CLAUDE_PLUGIN_ROOT. Mirrors
    sync_agency_agents.py's DEFAULT_DEST derivation."""
    return Path(__file__).resolve().parent.parent / "plugin"


def _catalog_root() -> Path:
    return _plugin_root() / "assets" / "agency-agents"


def _starter_root() -> Path:
    return _plugin_root() / "assets" / "starter-roster"


def _division_for(root: Path, path: Path) -> str | None:
    """First directory component of `path` relative to `root`, or None when
    `path` sits directly at `root` (a root-level file with no division —
    e.g. the catalog's ATTRIBUTION.md — or a flat starter-roster/references
    pool with no subdirectories)."""
    parts = path.relative_to(root).parts
    return parts[0] if len(parts) > 1 else None


def _search_candidate(path: Path, source: str, division: str | None) -> dict | None:
    """Build a raw candidate dict from a persona/agent markdown file, or
    None when it has no parseable frontmatter or no `name:` (the
    references/ pool may hold arbitrary non-agent files; skip those
    silently rather than erroring)."""
    text = path.read_text()
    fm = _frontmatter(path)
    name = fm.get("name")
    if not name:
        return None
    description = _unfold_block_scalar(_frontmatter_description(text) or "")
    domain = fm.get("domain", [])
    domain_tags = domain if isinstance(domain, list) else []
    return {
        "name": name,
        "source": source,
        "division": division,
        "description": description,
        "path": str(path.resolve()),
        "_domain_tags": domain_tags,
    }


def _search_pool(root: Path, source: str, require_division: bool) -> list[dict]:
    """All candidates under `root` for one source. A missing `root` yields
    an empty list, never an error — the starter roster and a home's
    references/ dir may both legitimately not exist yet."""
    if not root.is_dir():
        return []
    candidates = []
    for p in sorted(root.rglob("*.md")):
        division = _division_for(root, p)
        if require_division and division is None:
            continue  # root-level file (e.g. catalog's ATTRIBUTION.md), not a persona
        c = _search_candidate(p, source, division)
        if c:
            candidates.append(c)
    return candidates


def catalog_divisions() -> list[str]:
    """Division names (top-level directories) present in the vendored
    catalog, sorted. Used to populate search-candidates' zero-match
    "suggestions" regardless of whatever query/division/source filters
    produced the zero-match result."""
    root = _catalog_root()
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir())


def search_candidates(query: str, home: Path | None, division: str | None,
                       source: str) -> list[dict]:
    """Rank staffing candidates across the starter/catalog/references pools.

    `source` is one of "starter", "catalog", "references", "all". When
    "references" (or "all") is requested but `home` is None, the references
    pool simply contributes nothing — this is a pure function and never
    raises; the CLI (not this function) is responsible for treating an
    unusable `--source references` (no resolvable home) as an error
    (exit 2).

    `division` filters to candidates whose derived division matches
    case-insensitively (a candidate with no division — e.g. a flat starter
    roster entry — never matches a division filter).

    Scoring: the query is case-folded and split on whitespace into a SET
    of unique terms (duplicates never inflate a score); terms shorter than
    _MIN_SEARCH_TERM_LEN chars are dropped entirely (stopword floor); each
    surviving term scores 1 when it appears as a whole word
    (\\b-anchored regex — "manage" does not match "manager") in the
    candidate's name + description + domain tags. Returns only candidates
    with a nonzero score, ranked by score descending, then source priority
    (starter > references > catalog), then name.
    """
    sources = SEARCH_SOURCES if source == "all" else (source,)

    candidates: list[dict] = []
    if "starter" in sources:
        candidates.extend(_search_pool(_starter_root(), "starter", require_division=False))
    if "catalog" in sources:
        candidates.extend(_search_pool(_catalog_root(), "catalog", require_division=True))
    if "references" in sources and home is not None:
        candidates.extend(_search_pool(home / "references", "references", require_division=False))

    if division is not None:
        want = division.lower()
        candidates = [c for c in candidates if (c["division"] or "").lower() == want]

    terms = {t for t in re.split(r"\s+", query.strip().lower())
             if len(t) >= _MIN_SEARCH_TERM_LEN}
    term_res = [re.compile(rf"\b{re.escape(t)}\b") for t in terms]

    scored: list[dict] = []
    for c in candidates:
        haystack = " ".join(
            [c["name"], c["description"], " ".join(c["_domain_tags"])]).lower()
        score = sum(1 for t_re in term_res if t_re.search(haystack))
        if score <= 0:
            continue
        entry = {k: v for k, v in c.items() if k != "_domain_tags"}
        entry["score"] = score
        scored.append(entry)

    scored.sort(key=lambda c: (-c["score"], _SOURCE_PRIORITY[c["source"]], c["name"]))
    return scored


def _resolve_factory_home_best_effort() -> Path:
    """Best-effort factory home, for callers that work even without one.

    validate-persona must still work outside any factory home (denylist
    falls back to registry-derived names only), and assemble-context takes
    an explicit --wiki-root/--persona pair rather than a --home flag — a
    sentinel path is used so lookups scoped under the returned home (e.g.
    build_denylist's `home / "instructions" / "project-names.txt"`) simply
    never resolve to a real file when no factory home is registered.
    """
    reg_path = resolve_wiki._default_registry_path()
    recorded = resolve_wiki.load_factory_home(reg_path)
    return Path(recorded) if recorded else Path("/nonexistent-factory-home")


def _cmd_validate_persona(path_str: str, project: str | None = None) -> int:
    path = Path(path_str)
    if not path.is_file():
        print(json.dumps({"ok": False, "errors": [f"persona file not found: {path}"],
                          "warnings": []}))
        return 2
    denylist = build_denylist(_resolve_factory_home_best_effort())
    result = validate_persona(path, denylist, project=project)
    print(json.dumps(result))
    return 0 if result["ok"] else 1


def _cmd_validate_report(path_str: str) -> int:
    path = Path(path_str)
    if not path.is_file():
        print(json.dumps({"ok": False, "fields": {},
                          "errors": [f"report file not found: {path}"]}))
        return 2
    result = validate_report(path)
    print(json.dumps(result))
    return 0 if result["ok"] else 1


def _cmd_upgrade_persona(path_str: str, description: str | None) -> int:
    path = Path(path_str)
    if not path.is_file():
        print(json.dumps({"changed": False, "added_description": False, "fenced": False,
                          "error": f"persona file not found: {path}"}))
        return 2
    result = upgrade_persona(path, description)
    print(json.dumps(result))
    return 0


def _cmd_assemble_context(wiki_root_str: str, persona_str: str) -> int:
    persona_file = Path(persona_str)
    if not persona_file.is_file():
        print(json.dumps({"error": f"persona file not found: {persona_file}"}))
        return 2
    wiki_root = Path(wiki_root_str)
    if not wiki_root.is_dir():
        print(json.dumps({"error": f"wiki root not found: {wiki_root}"}))
        return 2

    home = _resolve_factory_home_best_effort()
    result = assemble_context(home, wiki_root, persona_file)
    print(json.dumps(result))
    return 0


def _cmd_anchors_unchanged(original_str: str, edited_str: str) -> int:
    original = Path(original_str)
    edited = Path(edited_str)
    unreadable = [str(p) for p in (original, edited) if not p.is_file()]
    if unreadable:
        print(json.dumps({"ok": False,
                          "reason": f"unreadable path(s): {', '.join(unreadable)}"}))
        return 2
    try:
        result = anchors_unchanged(original, edited)
    except OSError as exc:
        # A path that exists but can't be read (e.g. permissions) is still an
        # unreadable path: exit 2, the same branch as a missing file — never
        # a traceback the /improve skill can't branch on.
        print(json.dumps({"ok": False, "reason": f"unreadable path(s): {exc}"}))
        return 2
    print(json.dumps(result))
    return 0 if result["ok"] else 1


def _cmd_search_candidates(query: str, division: str | None, source: str) -> int:
    reg_path = resolve_wiki._default_registry_path()
    recorded = resolve_wiki.load_factory_home(reg_path)
    home = Path(recorded) if recorded and resolve_wiki.is_factory_home(Path(recorded)) else None

    if source == "references" and home is None:
        print(json.dumps({
            "results": [],
            "error": ("factory home not registered or moved — the references "
                      "pool requires a resolvable factory home; run: "
                      "python3 resolve_wiki.py register-factory-home <path>"),
        }))
        return 2

    results = search_candidates(query, home, division, source)
    out: dict = {"results": results}
    if not results:
        out["suggestions"] = catalog_divisions()
    print(json.dumps(out))
    return 0


def _load_factory_home_or_hint() -> str | None:
    """The registered factory home, or None with the standard error JSON
    already printed to stdout — shared by every subcommand that hard-
    requires a resolvable factory home (resolve-team, resolve-persona)."""
    reg_path = resolve_wiki._default_registry_path()
    recorded = resolve_wiki.load_factory_home(reg_path)
    if not recorded or not resolve_wiki.is_factory_home(Path(recorded)):
        print(json.dumps({
            "status": "error",
            "hint": ("factory home not registered or moved — run: "
                     "python3 resolve_wiki.py register-factory-home <path>"),
        }))
        return None
    return recorded


def _cmd_resolve_team(name: str, wiki_root_str: str | None) -> int:
    recorded = _load_factory_home_or_hint()
    if recorded is None:
        return 2

    wiki_root = Path(wiki_root_str) if wiki_root_str else None
    try:
        result = resolve_team(Path(recorded), name, wiki_root)
    except TeamError as exc:
        print(json.dumps({"status": "error", "hint": str(exc)}))
        return 2

    print(json.dumps(result))
    return 0


def _cmd_resolve_persona(slug: str, wiki_root_str: str | None) -> int:
    recorded = _load_factory_home_or_hint()
    if recorded is None:
        return 2

    wiki_root = Path(wiki_root_str) if wiki_root_str else None
    result = resolve_persona(Path(recorded), slug, wiki_root)
    if result is None:
        print(json.dumps({
            "status": "error",
            "hint": f"persona not found: {slug} (checked project layer and factory home)",
        }))
        return 2

    print(json.dumps(result))
    return 0


def _cmd_ack_fork(copy_path_str: str) -> int:
    copy_path = Path(copy_path_str)
    if not copy_path.is_file():
        print(json.dumps({"acked": False, "error": f"copy not found: {copy_path}"}))
        return 2

    # ack-fork hard-requires a resolvable factory home (the base hash is
    # recomputed against it) — same hint style as resolve-team, NOT a
    # misleading "base persona not found" against a sentinel path.
    recorded = _load_factory_home_or_hint()
    if recorded is None:
        return 2

    try:
        result = ack_fork(copy_path, Path(recorded))
    except AckForkError as exc:
        print(json.dumps({"acked": False, "error": str(exc)}))
        return 2
    except OSError as exc:
        # An unreadable copy (exists but e.g. permission-denied) is still
        # exit-2 JSON, never a traceback.
        print(json.dumps({"acked": False, "error": f"unreadable copy: {exc}"}))
        return 2

    print(json.dumps(result))
    return 0


def _cmd_list_copies(slug: str) -> int:
    home = _resolve_factory_home_best_effort()
    result = list_copies(slug, home)
    print(json.dumps(result))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Team operations for AI Factory teams.")
    subparsers = parser.add_subparsers(dest="subcommand")

    resolve_p = subparsers.add_parser(
        "resolve-team", help="Resolve a team's members against the factory home.")
    resolve_p.add_argument("name", help="Team id (teams/<name>.yaml stem).")
    resolve_p.add_argument(
        "--wiki-root", default=None,
        help="Project root: members resolve <wiki-root>/personas/<agent>.md first.")

    resolve_persona_p = subparsers.add_parser(
        "resolve-persona",
        help="Resolve a single persona by slug, project-over-factory precedence.")
    resolve_persona_p.add_argument("slug", help="Persona slug (agent filename stem).")
    resolve_persona_p.add_argument(
        "--wiki-root", default=None,
        help="Project root: resolves <wiki-root>/personas/<slug>.md first.")

    ack_fork_p = subparsers.add_parser(
        "ack-fork",
        help="Acknowledge a project-copy persona's drift: rewrite its recorded base-hash.")
    ack_fork_p.add_argument("copy_path", help="Path to the project-copy persona .md file.")

    list_copies_p = subparsers.add_parser(
        "list-copies",
        help="Scan every registered wiki for project-copy personas forked from <slug>.")
    list_copies_p.add_argument("slug", help="Base persona slug (agents/<slug>.md).")

    validate_p = subparsers.add_parser(
        "validate-persona", help="Validate a persona file's frontmatter and anchors.")
    validate_p.add_argument("path", help="Path to the persona .md file.")
    validate_p.add_argument(
        "--project", default=None,
        help="This project's own registry-basename: exempted from the denylist for this call.")

    validate_report_p = subparsers.add_parser(
        "validate-report",
        help="Validate a worker's fenced report block (the reporting contract).")
    validate_report_p.add_argument(
        "path", help="Path to a file containing the worker's returned output.")

    upgrade_p = subparsers.add_parser(
        "upgrade-persona",
        help="Idempotently upgrade a persona file (add description, fence anchors).")
    upgrade_p.add_argument("path", help="Path to the persona .md file.")
    upgrade_p.add_argument("--description", default=None,
                            help="Description text to insert if missing.")

    context_p = subparsers.add_parser(
        "assemble-context",
        help="Assemble budgeted per-persona context (orientation + prior positions).")
    context_p.add_argument("--wiki-root", required=True,
                            help="Path to the project root (contains a wiki/ directory).")
    context_p.add_argument("--persona", required=True, help="Path to the persona .md file.")

    anchors_p = subparsers.add_parser(
        "anchors-unchanged",
        help="Verify fenced Immutable Anchors are byte-identical between two persona files.")
    anchors_p.add_argument("original", help="Path to the original persona .md file.")
    anchors_p.add_argument("edited", help="Path to the edited persona .md file.")

    search_p = subparsers.add_parser(
        "search-candidates",
        help="Search starter/catalog/references pools for staffing candidates.")
    search_p.add_argument("--query", required=True, help="Search terms.")
    search_p.add_argument("--division", default=None,
                           help="Filter to a specific division (directory name).")
    search_p.add_argument("--source", default="all",
                           choices=["starter", "catalog", "references", "all"],
                           help="Which candidate pool(s) to search (default: all).")

    args = parser.parse_args(argv)

    if args.subcommand == "resolve-team":
        return _cmd_resolve_team(args.name, args.wiki_root)
    if args.subcommand == "resolve-persona":
        return _cmd_resolve_persona(args.slug, args.wiki_root)
    if args.subcommand == "ack-fork":
        return _cmd_ack_fork(args.copy_path)
    if args.subcommand == "list-copies":
        return _cmd_list_copies(args.slug)
    if args.subcommand == "validate-persona":
        return _cmd_validate_persona(args.path, args.project)
    if args.subcommand == "validate-report":
        return _cmd_validate_report(args.path)
    if args.subcommand == "upgrade-persona":
        return _cmd_upgrade_persona(args.path, args.description)
    if args.subcommand == "assemble-context":
        return _cmd_assemble_context(args.wiki_root, args.persona)
    if args.subcommand == "anchors-unchanged":
        return _cmd_anchors_unchanged(args.original, args.edited)
    if args.subcommand == "search-candidates":
        return _cmd_search_candidates(args.query, args.division, args.source)

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
