"""Capability table and harness report tests (Task 9).

``generators.harness`` is the single source of what each agent runtime
(claude-code, opencode, kilo, dsh) can enforce, in its own way: the
delivery/mechanism/activation/verification table, the agent-directory and
snippet-path constants, and the per-harness report rows built from a
profile. Nothing is rendered here — later tasks render agent files and
snippets from this table.
"""

from __future__ import annotations

from conftest import with_lead_only
from generators.harness import (
    CAPABILITIES,
    HARNESSES,
    HARNESS_CAPABILITIES,
    harness_report,
    unsupported_capabilities,
)


def test_every_cell_has_four_fields():
    for h in HARNESSES:
        for cap in CAPABILITIES:
            cell = HARNESS_CAPABILITIES[h][cap]
            assert set(cell) == {"delivery", "mechanism", "activation", "verification"}
            assert cell["delivery"] in {"file", "snippet", "prose", "unsupported"}
            assert cell["mechanism"] in {"tool-allowlist", "permission-rule", "hook", "sandbox", "ci-postfactum", "none"}
            assert cell["activation"] in {"automatic", "manual-selection", "not-applied"}
            assert cell["verification"] in {"generated", "docs-only", "smoke-tested"}

def test_delivery_matches_spec_table():
    d = lambda h, c: HARNESS_CAPABILITIES[h][c]["delivery"]
    assert d("claude-code", "read_only") == "file" and d("claude-code", "path_deny") == "snippet"
    assert d("opencode", "lead_no_write") == "file" and d("kilo", "stop_hook") == "unsupported"
    assert d("dsh", "agents") == "prose" and d("dsh", "path_deny") == "unsupported"

def test_report_rows_only_for_enabled_harnesses(minimal_profile):
    rows = harness_report(with_lead_only(minimal_profile, harnesses=["dsh"]))
    assert {r["harness"] for r in rows} == {"dsh"}
    assert len(rows) == len(CAPABILITIES)
    assert set(rows[0]) == {"harness", "capability", "delivery", "mechanism",
                            "activation", "verification", "artifact"}

def test_unsupported_capabilities():
    assert "stop_hook" in unsupported_capabilities()["kilo"]
    assert "path_deny" in unsupported_capabilities()["dsh"]

def test_smoke_tested_cells_pinned():
    """Task 14: exactly the cells whose runtime check actually passed carry
    ``smoke-tested``; every other cell stays ``docs-only``. Three, all
    opencode: ``agents`` — `opencode agent list` (fork 1.18.29-crpt.53) listed
    the four generated scaffold-* agents in a scratch repo; ``read_only`` and
    ``lead_no_write`` — probe-4a (docs/evals/orchestration-cost.md): with the
    singular ``permission`` map `opencode debug agent` resolved
    edit/write/bash/task to false, and a dispatched role's bash/apply_patch
    calls were refused by the harness. Claude Code has no sanctioned
    non-interactive listing; kilo and dsh are not installed."""
    smoke = {
        (h, c)
        for h in HARNESSES
        for c in CAPABILITIES
        if HARNESS_CAPABILITIES[h][c]["verification"] == "smoke-tested"
    }
    assert smoke == {("opencode", "agents"), ("opencode", "read_only"), ("opencode", "lead_no_write")}


def test_dsh_read_only_unsupported(minimal_profile):
    # Task-14 DSH ruling: a toolFilter on the subagent tool applies to
    # EVERY child — read-only cannot be delivered without denying writes
    # to the implementers.
    assert HARNESS_CAPABILITIES["dsh"]["read_only"]["delivery"] == "unsupported"
    assert "read_only" in unsupported_capabilities()["dsh"]


def _row(rows, harness, capability):
    return next(r for r in rows if r["harness"] == harness and r["capability"] == capability)


def test_report_artifacts_follow_rendered_snippets(minimal_profile):
    # Final-review finding: without the rendered set (legacy callers) every
    # snippet cell names the snippet path as before.
    profile = with_lead_only(minimal_profile, harnesses=["opencode", "dsh"])
    rows = harness_report(profile)
    assert _row(rows, "dsh", "stop_hook")["artifact"] == ".scaffold/harness/dsh.md"

    # With the rendered dict: only rendered snippet paths are named. The
    # opencode snippet is not in `rendered` here -> neither the path_deny
    # cell nor the default_agent naming appears; the rendered dsh snippet
    # is named.
    rendered = {".scaffold/harness/dsh.md": "..."}
    rows = harness_report(profile, rendered=rendered)
    assert _row(rows, "opencode", "path_deny")["artifact"] == ""
    assert _row(rows, "dsh", "stop_hook")["artifact"] == ".scaffold/harness/dsh.md"
    assert _row(rows, "opencode", "lead_no_write")["artifact"] == (
        ".opencode/agents/scaffold-*.md"
    )
    # The rendered opencode snippet names the default_agent pointer beside
    # the agent glob.
    rows = harness_report(
        profile, rendered={".scaffold/harness/opencode.md": "..."}
    )
    row = _row(rows, "opencode", "lead_no_write")
    assert ".opencode/agents/scaffold-*.md" in row["artifact"]
    assert ".scaffold/harness/opencode.md (default_agent)" in row["artifact"]
    # Without the snippet rendered (single mode), the row names only the file.
    single_rows = harness_report(
        dict(minimal_profile, harnesses=["opencode"]),
        rendered={"AGENTS.md": "..."},
    )
    assert _row(single_rows, "opencode", "lead_no_write")["artifact"] == (
        ".opencode/agents/scaffold-*.md"
    )


def test_report_through_documented_call_shape(minimal_profile):
    # SKILL.md init step 6 / update step 5: the orchestrator passes the
    # render output it already holds. With machine_deny zones the
    # path_deny snippets render and are named; with none, the snippet
    # cells go empty instead of naming files nobody wrote.
    from conftest import _with_machine_deny
    from generators.render import TEMPLATE_VERSION, render_all

    profile = with_lead_only(_with_machine_deny(minimal_profile))
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    rows = harness_report(profile, rendered=rendered)
    assert _row(rows, "claude-code", "path_deny")["artifact"] == (
        ".scaffold/harness/claude-code.md"
    )
    assert ".scaffold/harness/opencode.md (default_agent)" in (
        _row(rows, "opencode", "lead_no_write")["artifact"]
    )

    plain = dict(minimal_profile, harnesses=["claude-code", "opencode"])
    # Blank build/test commands and no deny zones: no snippet renders at
    # all — no row may name a snippet file. (The keys must stay present:
    # the templates read stack.commands.build/test under StrictUndefined.)
    plain["stack"] = {
        **plain["stack"],
        "commands": {"build": " ", "test": " ", "lint": "go vet ./..."},
    }
    plain_rendered = render_all(plain, {}, TEMPLATE_VERSION)
    assert not [p for p in plain_rendered if p.startswith(".scaffold/harness/")]
    rows = harness_report(plain, rendered=plain_rendered)
    assert _row(rows, "claude-code", "path_deny")["artifact"] == ""
    assert _row(rows, "opencode", "lead_no_write")["artifact"] == (
        ".opencode/agents/scaffold-*.md"
    )
