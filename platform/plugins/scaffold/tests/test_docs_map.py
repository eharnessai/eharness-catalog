"""Tests for docs-map.j2 (T30, owner request; Task 5 revision): the docs
tooling block of the generated map renders verbatim from the profile
(``conventions.docs_tooling``) and only when the list is non-empty — the
hard-coded methodology paragraphs (docs-diataxis skill, mkdocs default) are
gone; the idioms moved to the profile interview (SKILL.md).

The conditionality is structural and already in place (T10 precedent): the
map renders only for ``docs_layout == "recommended"`` (no docs pipeline);
under ``existing`` the client's docs root is not ours — the file is skipped
with a report record. No new gates are added here: these tests pin the
profile-driven block into the golden render and pin the existing-layout
skip on the docs-map path itself.
"""

from generators.render import (
    DOCS_MAP_PATH,
    DOCS_MAP_SKIP_REASON,
    TEMPLATE_VERSION,
    render_all,
    render_skips,
)


def _with_docs_existing(minimal_profile: dict) -> dict:
    return {
        **minimal_profile,
        "conventions": {
            **minimal_profile["conventions"],
            "docs_layout": "existing",
            "docs_map_path": "docs/wiki/_index.md",
        },
    }


def _with_docs_tooling(minimal_profile: dict, lines: list[str]) -> dict:
    return {
        **minimal_profile,
        "conventions": {
            **minimal_profile["conventions"],
            "docs_tooling": lines,
        },
    }


def test_docs_map_golden_contains_methodology_block(minimal_profile: dict) -> None:
    """The docs-tooling block renders verbatim from the profile
    (`conventions.docs_tooling`) and only when the list is non-empty:
    without it no heading renders at all (пусто → секция не выводится)."""
    content = render_all(minimal_profile, {}, TEMPLATE_VERSION)[DOCS_MAP_PATH]
    assert "## Инструменты документации" not in content
    profile = _with_docs_tooling(
        minimal_profile, ["структура — Diátaxis", "паблиш — mkdocs"]
    )
    content = render_all(profile, {}, TEMPLATE_VERSION)[DOCS_MAP_PATH]
    assert "## Инструменты документации" in content
    assert "- структура — Diátaxis" in content
    assert "- паблиш — mkdocs" in content


def test_docs_map_methodology_block_shape(minimal_profile: dict) -> None:
    """Docs-tooling block only: the heading plus one bullet per profile
    line, nothing else — no invented facts, no prose between the bullets."""
    profile = _with_docs_tooling(
        minimal_profile, ["структура — Diátaxis", "паблиш — mkdocs"]
    )
    content = render_all(profile, {}, TEMPLATE_VERSION)[DOCS_MAP_PATH]
    block = content.split("## Инструменты документации", 1)[1]
    prose = [line for line in block.splitlines() if line.strip()]
    assert prose == [
        "- структура — Diátaxis",
        "- паблиш — mkdocs",
    ], f"docs-tooling block must stay exactly the profile lines: {prose!r}"
    assert "http" not in block  # profile lines, not a link farm
    assert "TODO" not in block  # nothing for a human to fill here


def test_docs_map_methodology_does_not_break_single_source_header(
    minimal_profile: dict,
) -> None:
    """The block sits in the body: the contract-3 marker stays on line 1,
    the single-source header on line 2, exactly one header in the file."""
    content = render_all(minimal_profile, {}, TEMPLATE_VERSION)[DOCS_MAP_PATH]
    lines = content.splitlines()
    assert lines[0].startswith(
        f"<!-- scaffold: generated v{TEMPLATE_VERSION} from docs-map.j2"
    )
    assert lines[1].startswith("<!-- single-source: править профиль")
    assert content.count("<!-- single-source:") == 1


def test_docs_map_methodology_not_in_nav_sections(minimal_profile: dict) -> None:
    """check-scaffold parses only «## Navigation» / «## Skills» sections for
    backtick paths — the methodology section must not use those names, so
    its `docs-diataxis` token is never treated as a repo-relative link."""
    content = render_all(minimal_profile, {}, TEMPLATE_VERSION)[DOCS_MAP_PATH]
    heading_lines = [
        line for line in content.splitlines() if line.startswith("## ")
    ]
    assert "## Navigation" not in heading_lines
    assert "## Skills" not in heading_lines


def test_docs_map_absent_for_existing_layout(minimal_profile: dict) -> None:
    """Structural conditionality (T10): with an existing docs pipeline the
    map is never rendered — the methodology block has no other entry point
    and no new gate is introduced."""
    profile = _with_docs_existing(minimal_profile)
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert DOCS_MAP_PATH not in rendered
    skips = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert skips[DOCS_MAP_PATH] == DOCS_MAP_SKIP_REASON
