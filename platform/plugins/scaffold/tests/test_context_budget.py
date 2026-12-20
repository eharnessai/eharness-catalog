"""Tests for the context-budget measurement (T14).

``measure_context_budget`` counts lines / estimates tokens of the FINAL
rendered AGENTS.md (single-source headers already prefixed by render_all)
and warns over CONTEXT_LINES_LIMIT with the top-3 heaviest ``## `` sections.
Advisory only: the render itself never fails, and the measurement never
changes content (determinism constraint).
"""

import pytest

from generators.render import (
    AGENTS_MD_PATH,
    CONTEXT_LINES_LIMIT,
    TEMPLATE_VERSION,
    _top_sections,
    measure_context_budget,
    render_all,
)


def _render(minimal_profile: dict, extra: dict | None = None) -> dict[str, str]:
    return render_all(minimal_profile, {}, TEMPLATE_VERSION, extra=extra)


def test_compact_profile_stays_under_limit(minimal_profile: dict) -> None:
    """Verify clause: a compact profile triggers no warning."""
    budget = measure_context_budget(_render(minimal_profile))
    assert budget["limit"] == CONTEXT_LINES_LIMIT == 200
    assert budget["exceeded"] is False
    assert budget["warning"] is None
    assert 0 < budget["lines"] <= CONTEXT_LINES_LIMIT
    # tokens = chars/4 heuristic, integer
    assert budget["tokens_estimate"] >= 0


def test_over_limit_fixture_triggers_warning_with_sections(
    minimal_profile: dict,
) -> None:
    """Verify clause: a fixture-monolith (>500 lines of AGENTS.md) triggers
    the warning with the heaviest sections and the fix advice."""
    preserved = [
        {
            "title": f"Handover rule {i}",
            "content": "\n".join(f"- non-inferable line {j}" for j in range(20)),
        }
        for i in range(30)
    ]
    rendered = _render(minimal_profile, extra={"preserved": preserved})
    budget = measure_context_budget(rendered)
    assert budget["lines"] > CONTEXT_LINES_LIMIT
    assert budget["exceeded"] is True
    warning = budget["warning"]
    assert warning
    assert str(budget["lines"]) in warning
    assert str(CONTEXT_LINES_LIMIT) in warning
    assert "токенов" in warning and "chars/4" in warning
    assert "on-demand" in warning
    # Top sections come from the FINAL content (after T25 header prefixing):
    # the preserved handover bulk is one heavy `## ` section.
    assert budget["top_sections"], "no sections parsed from AGENTS.md"
    assert budget["top_sections"][0][0] == "Preserved"
    assert budget["top_sections"][0][1] <= budget["lines"]
    assert len(budget["top_sections"]) <= 3
    for title, _n in budget["top_sections"]:
        assert title in warning


def test_warning_counts_final_content_not_template(minimal_profile: dict) -> None:
    """The counter runs on the rendered+prefixed content: lines of the dict
    entry match exactly what measure_context_budget reports."""
    rendered = _render(minimal_profile)
    budget = measure_context_budget(rendered)
    assert budget["lines"] == len(rendered[AGENTS_MD_PATH].splitlines())
    assert budget["tokens_estimate"] == len(rendered[AGENTS_MD_PATH]) // 4


def test_measurement_does_not_change_content(minimal_profile: dict) -> None:
    """Determinism constraint: measuring is a pure read of the render."""
    rendered = _render(minimal_profile)
    before = dict(rendered)
    measure_context_budget(rendered)
    assert rendered == before


def test_missing_agents_md_is_no_warning() -> None:
    """AGENTS.md skipped (e.g. target_skips) — nothing to budget, no crash."""
    budget = measure_context_budget({"ai/module-index.md": "# index\n"})
    assert budget["exceeded"] is False
    assert budget["warning"] is None
    assert budget["lines"] == 0
    assert budget["top_sections"] == []


def test_top_sections_parses_heading_blocks() -> None:
    """Parser unit: `## ` sections run to the next heading; preamble text
    (marker, single-source header, intro) is not a section; ties broken by
    document order is not required — only top-N by size."""
    content = "\n".join(
        [
            "<!-- marker -->",
            "<!-- single-source: ... -->",
            "intro paragraph",
            "## Alpha",
            *["a" for _ in range(5)],
            "## Beta",
            *["b" for _ in range(9)],
            "## Gamma",
            *["c" for _ in range(7)],
        ]
    )
    assert _top_sections(content) == [("Beta", 9), ("Gamma", 7), ("Alpha", 5)]
    assert _top_sections(content, count=2) == [("Beta", 9), ("Gamma", 7)]
    # A file without any `## ` heading has no sections at all.
    assert _top_sections("no headings here\n") == []


@pytest.mark.parametrize(
    ("lines_count", "expect_warning"),
    [
        (CONTEXT_LINES_LIMIT, False),   # exactly at the limit: no warning
        (CONTEXT_LINES_LIMIT + 1, True),  # one line over: warning fires
    ],
)
def test_budget_boundary(lines_count: int, expect_warning: bool) -> None:
    """The boundary is exact: AGENTS.md at CONTEXT_LINES_LIMIT stays clean,
    one line over flips exceeded and the warning."""
    content = "\n".join(f"строка {i}" for i in range(lines_count)) + "\n"
    budget = measure_context_budget({AGENTS_MD_PATH: content})
    assert budget["lines"] == lines_count
    assert budget["exceeded"] is expect_warning
    assert (budget["warning"] is not None) is expect_warning


def test_agents_md_limit_is_200():
    assert measure_context_budget({"AGENTS.md": "# x\n"})["limit"] == CONTEXT_LINES_LIMIT == 200

def test_startup_counts_agents_md_plus_agent_metadata_per_harness():
    rendered = {"AGENTS.md": "\n".join(f"l{i}" for i in range(150)),
                ".claude/agents/scaffold-docs-reader.md": "---\nname: x\ndescription: y\n---\nbody\nbody\n",
                ".opencode/agents/scaffold-docs-reader.md": "---\ndescription: y\nmode: subagent\n---\nbody\n"}
    b = measure_context_budget(rendered, {"harnesses": ["claude-code", "opencode"]})
    assert b["startup"] == {"claude-code": {"lines": 152, "limit": 200, "exceeded": False},
                            "opencode": {"lines": 152, "limit": 200, "exceeded": False}}

def test_startup_exceeded_gives_warning():
    rendered = {"AGENTS.md": "\n".join(f"l{i}" for i in range(199)),
                ".claude/agents/scaffold-docs-reader.md": "---\nname: x\ndescription: y\n---\n"}
    b = measure_context_budget(rendered, {"harnesses": ["claude-code"]})
    assert b["startup"]["claude-code"]["exceeded"] is True
    assert "claude-code" in b["startup_warning"]
def test_artifact_lines_reported():
    b = measure_context_budget({"AGENTS.md": "a\nb\n", "ai/risks.md": "x\n"})
    assert b["artifact_lines"] == {"AGENTS.md": 2, "ai/risks.md": 1}
