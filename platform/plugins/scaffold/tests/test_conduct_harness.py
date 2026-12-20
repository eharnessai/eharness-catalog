"""Conduct harness adapters (conduct Task 3): capability cells, snippets,
report artifact, warnings.

The four new capability cells (stage_gates, kernel_verdict, subagent_scope,
delivery_receipt) are pinned cell for cell to spec 7.1; the compiled
config fragments follow spec 7.2 (path_deny gains the core zones and loses
the never-matching ``Write(...)`` rules; stage_gates is one JSON block for
claude-code only); harness_report names the CI audit script for every
ci-postfactum cell; harness_warnings gains the two conduct warnings of
spec 12 — both pure over the profile, both silent without the opt-in.
"""

from __future__ import annotations

from conftest import _fenced_json, _with_machine_deny
from generators.harness import (
    CAPABILITIES,
    HARNESSES,
    HARNESS_CAPABILITIES,
    harness_report,
    harness_warnings,
)
from generators.paths import CHECK_SCRIPT_NAME
from generators.render import TEMPLATE_VERSION, render_all

HOOK_COMMAND = (
    'python3 -I "$CLAUDE_PROJECT_DIR/.scaffold/check-scaffold.py" --admit'
)


def conduct_profile(
    minimal_profile: dict,
    *,
    harnesses: list[str] | None = None,
    ask: tuple[str, ...] = (),
    zones: tuple[str, ...] | None = None,
) -> dict:
    """Minimal valid profile with the conduct target opted in."""
    p = {**minimal_profile, "targets": [*minimal_profile["targets"], "conduct"]}
    if harnesses is not None:
        p["harnesses"] = list(harnesses)
    if ask:
        p["conduct"] = {"ask": list(ask)}
    if zones is not None:
        p["forbidden_zones"] = [
            {"path": zone, "rule": "do-not-edit", "machine_deny": True}
            for zone in zones
        ]
    return p


def headings(snippet: str) -> set[str]:
    return {
        line[3:].strip() for line in snippet.splitlines() if line.startswith("## ")
    }


# ── Capability table (spec 7.1) ──────────────────────────────────────────────


def _cell(delivery: str, mechanism: str, activation: str) -> dict:
    return {
        "delivery": delivery,
        "mechanism": mechanism,
        "activation": activation,
        "verification": "docs-only",
    }


def test_capability_table_new_cells():
    """All sixteen new cells (4 capabilities x 4 harnesses), exactly as
    spec 7.1, inserted after stop_hook and before background."""
    assert CAPABILITIES == (
        "agents", "read_only", "path_deny", "lead_no_write", "stop_hook",
        "stage_gates", "kernel_verdict", "subagent_scope", "delivery_receipt",
        "background",
    )
    expected = {
        "stage_gates": {
            "claude-code": _cell("snippet", "hook", "not-applied"),
            "opencode": _cell("prose", "none", "not-applied"),
            "kilo": _cell("prose", "none", "not-applied"),
            "dsh": _cell("prose", "none", "not-applied"),
        },
        "kernel_verdict": {
            "claude-code": _cell("snippet", "hook", "not-applied"),
            "opencode": _cell("file", "ci-postfactum", "not-applied"),
            "kilo": _cell("file", "ci-postfactum", "not-applied"),
            "dsh": _cell("file", "ci-postfactum", "not-applied"),
        },
        "subagent_scope": {
            "claude-code": _cell("snippet", "hook", "not-applied"),
            "opencode": _cell("unsupported", "none", "not-applied"),
            "kilo": _cell("unsupported", "none", "not-applied"),
            "dsh": _cell("unsupported", "none", "not-applied"),
        },
        "delivery_receipt": {
            harness: _cell("file", "ci-postfactum", "not-applied")
            for harness in HARNESSES
        },
    }
    for cap, cells in expected.items():
        for harness, cell in cells.items():
            assert HARNESS_CAPABILITIES[harness][cap] == cell, (harness, cap)


# ── path_deny fragment (spec 7.2) ────────────────────────────────────────────


def test_path_deny_claude_code_change_is_exactly_write_removal(minimal_profile):
    """Without conduct the claude-code deny list is the old one minus the
    Write entries: Edit(path) covers every built-in file-editing tool, a
    Write(path) rule matches nothing (fact check 3). No Write( anywhere."""
    profile = _with_machine_deny(minimal_profile, "vendor")
    profile["forbidden_zones"].append(
        {"path": "deep/nested", "rule": "do-not-edit", "machine_deny": True}
    )
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    cc = _fenced_json(rendered[".scaffold/harness/claude-code.md"])
    assert {"permissions": {"deny": ["Edit(./vendor/**)", "Edit(./deep/nested/**)"]}} in cc
    for path, content in rendered.items():
        if path.startswith(".scaffold/harness/"):
            assert "Write(" not in content, path


def test_path_deny_with_conduct_includes_core_zones(minimal_profile):
    """With conduct the zones are the core (.git, .scaffold) first, then the
    profile's machine_deny zones in profile order, no duplicates — and the
    fragment renders with no profile zones at all (claude-code, opencode,
    kilo; dsh's cell is unsupported)."""
    profile = conduct_profile(
        minimal_profile,
        harnesses=["claude-code", "opencode", "kilo"],
        zones=(".git", "vendor"),
    )
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    cc = _fenced_json(rendered[".scaffold/harness/claude-code.md"])
    assert {
        "permissions": {
            "deny": [
                "Edit(./.git/**)",
                "Edit(./.scaffold/**)",
                "Edit(./vendor/**)",
            ]
        }
    } in cc
    for harness in ("opencode", "kilo"):
        blocks = _fenced_json(rendered[f".scaffold/harness/{harness}.md"])
        edit = [b for b in blocks if "permission" in b][0]["permission"]["edit"]
        assert list(edit) == [".git/*", ".scaffold/*", "vendor/*"], harness

    # No profile zones: core zones alone still render the fragment.
    bare = render_all(
        conduct_profile(minimal_profile, harnesses=["claude-code", "opencode", "kilo"]),
        {},
        TEMPLATE_VERSION,
    )
    cc_bare = _fenced_json(bare[".scaffold/harness/claude-code.md"])
    assert {
        "permissions": {"deny": ["Edit(./.git/**)", "Edit(./.scaffold/**)"]}
    } in cc_bare
    for harness in ("opencode", "kilo"):
        blocks = _fenced_json(bare[f".scaffold/harness/{harness}.md"])
        edit = [b for b in blocks if "permission" in b][0]["permission"]["edit"]
        assert list(edit) == [".git/*", ".scaffold/*"], harness
    # dsh gets no fragment: its path_deny cell is unsupported.
    dsh = render_all(
        conduct_profile(minimal_profile, harnesses=["dsh"]), {}, TEMPLATE_VERSION
    )
    assert ".scaffold/harness/dsh.md" not in dsh or "path_deny" not in headings(
        dsh.get(".scaffold/harness/dsh.md", "")
    )


def test_path_deny_without_conduct_and_zones_renders_no_snippet(minimal_profile):
    """Without conduct and without machine_deny zones there is no path_deny
    fragment: opencode and kilo produce no snippet file at all, claude-code's
    snippet (stop hook only) carries no path_deny heading."""
    plain = dict(minimal_profile, harnesses=["claude-code", "opencode", "kilo"])
    rendered = render_all(plain, {}, TEMPLATE_VERSION)
    assert ".scaffold/harness/opencode.md" not in rendered
    assert ".scaffold/harness/kilo.md" not in rendered
    assert "path_deny" not in headings(rendered[".scaffold/harness/claude-code.md"])


# ── stage_gates fragment (spec 7.2) ──────────────────────────────────────────


def _spec_stage_gates(ask: list[str] | None = None) -> dict:
    """The spec 7.2 JSON block; hooks content is the IR hook verbatim."""
    data: dict = {}
    if ask:
        data["permissions"] = {"ask": ask}
    data["hooks"] = {
        "PreToolUse": [
            {
                "matcher": "Edit|Write",
                "hooks": [{"type": "command", "command": HOOK_COMMAND}],
            }
        ]
    }
    return data


def test_stage_gates_fragment_matches_spec(minimal_profile):
    """One JSON block per spec 7.2: permissions.ask carries the ask_commands
    pairs in ask order; hooks carries the IR hook (matcher + command with
    the double quotes inside the JSON string)."""
    profile = conduct_profile(
        minimal_profile, harnesses=["claude-code"], ask=("commit", "push")
    )
    snippet = render_all(profile, {}, TEMPLATE_VERSION)[".scaffold/harness/claude-code.md"]
    assert _spec_stage_gates([
        "Bash(git commit)",
        "Bash(git commit *)",
        "Bash(git push)",
        "Bash(git push *)",
    ]) in _fenced_json(snippet)
    # The command keeps its double quotes inside the JSON string (escaped
    # as JSON mandates, nothing more — no \\u escapes): ready to paste.
    assert '"command": "python3 -I \\"$CLAUDE_PROJECT_DIR/' in snippet
    assert 'check-scaffold.py\\" --admit"' in snippet


def test_stage_gates_without_ask_has_no_permissions_key(minimal_profile):
    """Empty conduct.ask: the key permissions is absent, hooks remains."""
    profile = conduct_profile(minimal_profile, harnesses=["claude-code"])
    blocks = _fenced_json(render_all(profile, {}, TEMPLATE_VERSION)[
        ".scaffold/harness/claude-code.md"
    ])
    gates = [b for b in blocks if "hooks" in b and "Stop" not in b.get("hooks", {})]
    assert len(gates) == 1
    assert list(gates[0]) == ["hooks"]
    assert gates[0] == _spec_stage_gates()


def test_stage_gates_only_with_conduct_and_claude_code(minimal_profile):
    """stage_gates renders only for claude-code and only with conduct:
    opencode and kilo get no ask rules (the form is unverified on the
    owner's build) and no stage_gates fragment."""
    without = render_all(
        dict(minimal_profile, harnesses=["claude-code"]), {}, TEMPLATE_VERSION
    )
    assert "stage_gates" not in headings(without[".scaffold/harness/claude-code.md"])

    other = render_all(
        conduct_profile(minimal_profile, harnesses=["opencode", "kilo"], ask=("commit",)),
        {},
        TEMPLATE_VERSION,
    )
    for harness in ("opencode", "kilo"):
        assert "stage_gates" not in headings(other[f".scaffold/harness/{harness}.md"])
        assert "Bash(git commit)" not in other[f".scaffold/harness/{harness}.md"]

    both = render_all(
        conduct_profile(
            minimal_profile, harnesses=["claude-code", "opencode"], ask=("commit",)
        ),
        {},
        TEMPLATE_VERSION,
    )
    assert "stage_gates" in headings(both[".scaffold/harness/claude-code.md"])
    assert "stage_gates" not in headings(both[".scaffold/harness/opencode.md"])


# ── harness_report: ci-postfactum artifact ───────────────────────────────────


def _row(rows, harness, capability):
    return next(
        r for r in rows if r["harness"] == harness and r["capability"] == capability
    )


def test_harness_report_ci_artifact(minimal_profile):
    """Every ci-postfactum cell names the CI audit script as its artifact;
    other cells are computed as today (claude-code's kernel_verdict rides
    the stage_gates snippet, so it names the snippet path)."""
    profile = dict(minimal_profile, harnesses=list(HARNESSES))
    rows = harness_report(profile)
    for row in rows:
        if row["mechanism"] == "ci-postfactum":
            assert row["artifact"] == CHECK_SCRIPT_NAME, row
        elif (row["harness"], row["capability"]) == ("claude-code", "kernel_verdict"):
            assert row["artifact"] == ".scaffold/harness/claude-code.md"
    # The override holds with the rendered dict passed too: the audit script
    # is always rendered by the orchestrator, unlike the pasted snippets.
    rows = harness_report(profile, rendered={"AGENTS.md": "..."})
    assert _row(rows, "dsh", "kernel_verdict")["artifact"] == CHECK_SCRIPT_NAME
    assert _row(rows, "kilo", "delivery_receipt")["artifact"] == CHECK_SCRIPT_NAME


# ── harness_warnings (spec 12) ───────────────────────────────────────────────


def test_harness_warnings_conduct_hook(minimal_profile):
    """Warning 1: the stage_gates fragment makes the hook execute the repo's
    python script on every developer's machine — paste only with the
    team's consent."""
    profile = conduct_profile(minimal_profile, harnesses=["claude-code"])
    matched = [
        w for w in harness_warnings(profile)
        if "stage_gates" in w and "на машине каждого разработчика" in w
    ]
    assert len(matched) == 1
    assert "check-scaffold.py" in matched[0]
    assert "согласия команды" in matched[0]
    # mvp-aware like the stop-hook warning: no snippet, no warning.
    mvp = conduct_profile(minimal_profile, harnesses=["claude-code"])
    mvp["readiness"] = "mvp"
    assert not any("stage_gates" in w for w in harness_warnings(mvp))


def test_harness_warnings_no_hook_host(minimal_profile):
    """Warning 2: conduct active but no enabled harness has a hook
    mechanism — stage enforcement is prose plus the CI check."""
    profile = conduct_profile(minimal_profile, harnesses=["opencode", "kilo"])
    matched = [w for w in harness_warnings(profile) if "только проза" in w]
    assert len(matched) == 1
    # With claude-code enabled the hook exists — no such warning.
    with_hook = conduct_profile(minimal_profile, harnesses=["claude-code", "kilo"])
    assert not any("только проза" in w for w in harness_warnings(with_hook))


def test_no_warnings_without_conduct(minimal_profile):
    """Without the opt-in the warnings are exactly today's: no conduct
    warning appears for any harness set."""
    for harnesses in ([], ["claude-code"], ["opencode", "kilo", "dsh"]):
        profile = dict(minimal_profile, harnesses=harnesses)
        warnings = harness_warnings(profile)
        assert not any("stage_gates" in w or "conduct" in w for w in warnings), harnesses


def test_conduct_skipped_by_human_no_warnings(minimal_profile):
    """`conduct` in ``targets`` AND in ``target_skips``: the human skipped
    the target, so nothing renders — the warnings must treat it as
    "not rendering", the same way ``render_skips`` does (review carry-over
    to Task 6): no conduct warning fires."""
    profile = conduct_profile(minimal_profile, harnesses=["claude-code"])
    profile["target_skips"] = [
        {"target": "conduct", "reason": "hands off, регламент рукописный"}
    ]
    warnings = harness_warnings(profile)
    assert not any("conduct" in w or "stage_gates" in w for w in warnings)


def test_snippet_fragment_does_not_shadow_conduct_imports():
    """No parameter of ``_snippet_fragment`` may shadow a name this module
    imports from ``generators.conduct``: the ``conduct_active`` parameter
    used to hide the imported function of the same name inside the whole
    module namespace (review carry-over to Task 6)."""
    import inspect

    from generators import conduct, harness

    shared = {
        name
        for name in dir(harness)
        if not name.startswith("_")
        and getattr(conduct, name, None) is getattr(harness, name)
    }
    params = set(inspect.signature(harness._snippet_fragment).parameters)
    assert not params & shared
