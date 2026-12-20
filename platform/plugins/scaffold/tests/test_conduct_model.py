"""Conduct IR model tests (conduct Task 1).

``build_ir`` is the one machine-readable source of conduct rules
(.scaffold/conduct.runtime.json): key order, rule set and the
per-harness mechanism table are pinned here so Tasks 2-5 render and
audit exactly what this module builds. Profile cross-field behaviour
lives in test_conduct_profile.py.
"""

from __future__ import annotations

import json

import pytest

from generators.conduct import (
    ACTION_COMMANDS,
    ACTIVE_STATES,
    CARD_STATES,
    CONDUCT_SCHEMA,
    CORE_DENY_PATHS,
    OWNER_ONLY_STATES,
    RULE_MECHANISM,
    FROZEN_SCOPE_STATES,
    ConductError,
    ask_commands,
    build_ir,
)

VERSION = "0.5.0"

# Spec 6.3, top-level key order (hook last, only with claude-code).
IR_KEYS = [
    "generated",
    "schema",
    "repo",
    "card",
    "transitions",
    "status_control",
    "rules",
    "harnesses",
    "hook",
]

HOOK = {
    "event": "PreToolUse",
    "matcher": "Edit|Write",
    "command": 'python3 -I "$CLAUDE_PROJECT_DIR/.scaffold/check-scaffold.py" --admit',
}


def conduct_profile(minimal_profile: dict, *, harnesses=None, ask=()) -> dict:
    """Minimal valid profile with the conduct target opted in."""
    p = {**minimal_profile, "targets": [*minimal_profile["targets"], "conduct"]}
    if ask:
        p["conduct"] = {"ask": list(ask)}
    if harnesses is not None:
        p["harnesses"] = list(harnesses)
    return p


def rule_keys(ir: dict) -> list[str]:
    return [f"{rule['id']}@{rule['source']}" for rule in ir["rules"]]


def test_ir_minimal_shape(minimal_profile: dict) -> None:
    """No harnesses, no zones, empty ask: four core rules, no ask rule,
    no hook key — and the top-level key order of spec 6.3."""
    ir = build_ir(minimal_profile, version=VERSION)

    assert list(ir) == IR_KEYS[:-1]
    assert "hook" not in ir
    assert ir["generated"] == (
        f"scaffold: generated v{VERSION} from conduct-runtime.j2; "
        "ручные правки обнаруживаются на update"
    )
    assert ir["schema"] == CONDUCT_SCHEMA
    assert ir["repo"] == "minimal-client"

    assert list(ir["card"]) == [
        "dir",
        "template",
        "service_globs",
        "states",
        "active_states",
        "owner_only_states",
        "initial_state",
        "agent_transitions",
    ]
    assert ir["card"]["dir"] == "docs/tasks"
    assert ir["card"]["template"] == "docs/tasks/task-card.template.md"
    assert ir["card"]["service_globs"] == ["docs/tasks/**"]
    assert ir["card"]["states"] == list(CARD_STATES)
    assert ir["card"]["active_states"] == list(ACTIVE_STATES)
    assert ir["card"]["owner_only_states"] == list(OWNER_ONLY_STATES)
    assert ir["card"]["initial_state"] == "PLANNED"
    assert ir["card"]["agent_transitions"] == [["RUNNING", "SUBMITTED"]]

    assert rule_keys(ir) == [
        "write.needs_running_card@core",
        "write.deny_zone@core",
        "card.owner_only_state@core",
        "card.scope_frozen@core",
    ]
    for rule in ir["rules"]:
        assert rule["effect"] == "deny"
        assert rule["tool"] == "file-write"
        assert "detail" in rule and "remediation_hint" in rule
    assert ir["rules"][1]["paths"] == list(CORE_DENY_PATHS)
    assert ir["rules"][3]["states"] == list(FROZEN_SCOPE_STATES)
    assert ir["harnesses"] == {}
    assert ir["status_control"] == {}

    assert ir["transitions"] == [
        {"from": "PLANNED", "to": "RUNNING", "by": "owner"},
        {"from": "RUNNING", "to": "SUBMITTED", "by": "implementer"},
        {"from": "SUBMITTED", "to": "ACCEPTED", "by": "owner"},
        {"from": "SUBMITTED", "to": "CHANGES_REQUESTED", "by": "owner"},
        {"from": "CHANGES_REQUESTED", "to": "RUNNING", "by": "owner"},
    ]


def test_ir_card_transition_gate_keys(minimal_profile: dict) -> None:
    """Spec 6.3 / final review: the card block carries ``initial_state``
    and ``agent_transitions`` right after ``owner_only_states`` — the hook
    enforces exactly these, so a card forged straight in SUBMITTED with a
    wide write_scope is impossible. Both constants are derived from the
    existing vocabulary: the first card state and the implementer's
    transitions of §6.1."""
    from generators.conduct import AGENT_TRANSITIONS, INITIAL_STATE

    ir = build_ir(conduct_profile(minimal_profile), version=VERSION)
    keys = list(ir["card"])
    assert keys[keys.index("owner_only_states") + 1:] == [
        "initial_state",
        "agent_transitions",
    ]
    assert INITIAL_STATE == "PLANNED"
    assert AGENT_TRANSITIONS == (("RUNNING", "SUBMITTED"),)
    assert ir["card"]["initial_state"] == INITIAL_STATE
    assert ir["card"]["agent_transitions"] == [
        list(pair) for pair in AGENT_TRANSITIONS
    ]


def test_ir_with_zones_and_ask(minimal_profile: dict) -> None:
    """Profile zones land as one profile-override rule (caller-normalized
    paths, ``/**`` appended), each ask action as its own bash rule, and
    claude-code adds the hook block."""
    profile = conduct_profile(
        minimal_profile, harnesses=["claude-code"], ask=["commit", "push"]
    )
    ir = build_ir(profile, deny_zones=["vendor", "deep/nested"], version=VERSION)

    assert list(ir) == IR_KEYS
    assert ir["hook"] == HOOK

    assert rule_keys(ir) == [
        "write.needs_running_card@core",
        "write.deny_zone@core",
        "write.deny_zone@profile-override",
        "card.owner_only_state@core",
        "card.scope_frozen@core",
        "action.ask@profile-override",
        "action.ask@profile-override",
    ]
    override = ir["rules"][2]
    assert override["effect"] == "deny"
    assert override["tool"] == "file-write"
    assert override["paths"] == ["vendor/**", "deep/nested/**"]

    assert ir["rules"][4]["states"] == list(FROZEN_SCOPE_STATES)
    assert ir["rules"][5]["effect"] == "ask"
    assert ir["rules"][5]["tool"] == "bash"
    assert ir["rules"][5]["actions"] == ["commit"]
    assert ir["rules"][6]["actions"] == ["push"]

    # harnesses has a mechanism for exactly every present rule (two ask
    # rules share one <id>@<source> key — spec keys the map, not the list),
    # in first-appearance rule order.
    assert list(ir["harnesses"]["claude-code"]) == list(
        dict.fromkeys(rule_keys(ir))
    )

    # Empty zones: no override rule at all.
    no_zones = build_ir(profile, version=VERSION)
    assert "write.deny_zone@profile-override" not in rule_keys(no_zones)


@pytest.mark.parametrize("harnesses", [
    ["claude-code"],
    ["opencode"],
    ["kilo"],
    ["dsh"],
    ["claude-code", "opencode", "kilo", "dsh"],
])
def test_ir_mechanisms_follow_table(minimal_profile, harnesses) -> None:
    """Every enabled harness gets a mechanism for exactly every rule in
    the IR, and each value comes from RULE_MECHANISM (spec 7.3)."""
    profile = conduct_profile(
        minimal_profile, harnesses=harnesses, ask=["merge"]
    )
    ir = build_ir(profile, deny_zones=["vendor"], version=VERSION)

    assert list(ir["harnesses"]) == harnesses
    for harness in harnesses:
        assert ir["harnesses"][harness] == {
            key: RULE_MECHANISM[(key, harness)] for key in rule_keys(ir)
        }


def test_ir_status_control_names_who_changes_state(minimal_profile: dict) -> None:
    """status_control says per harness who moves which state: hook
    mechanism on claude-code, prose everywhere else; the owner /
    implementer lists follow the transitions table (spec 6.1)."""
    profile = conduct_profile(
        minimal_profile, harnesses=["claude-code", "opencode", "dsh"]
    )
    ir = build_ir(profile, version=VERSION)

    assert ir["status_control"]["claude-code"]["mechanism"] == "hook"
    for harness in ("opencode", "dsh"):
        assert ir["status_control"][harness]["mechanism"] == "prose"

    for control in ir["status_control"].values():
        assert control["owner"] == [
            "PLANNED->RUNNING",
            "SUBMITTED->ACCEPTED",
            "SUBMITTED->CHANGES_REQUESTED",
            "CHANGES_REQUESTED->RUNNING",
        ]
        assert control["implementer"] == ["RUNNING->SUBMITTED"]


def test_ir_deterministic(minimal_profile: dict) -> None:
    """Two builds of the same profile serialize byte-identically — the
    sha256 manifest depends on it."""
    profile = conduct_profile(
        minimal_profile, harnesses=["claude-code", "opencode"], ask=["push"]
    )
    a = json.dumps(
        build_ir(profile, deny_zones=["vendor"], version=VERSION),
        ensure_ascii=False,
        indent=2,
        sort_keys=False,
    )
    b = json.dumps(
        build_ir(profile, deny_zones=["vendor"], version=VERSION),
        ensure_ascii=False,
        indent=2,
        sort_keys=False,
    )
    assert a == b


def test_ask_commands_pairs() -> None:
    """Each action yields the exact command and its any-args pair, in ask
    order; empty ask yields no commands."""
    assert ask_commands([]) == []
    assert ask_commands(["commit", "push"]) == [
        "Bash(git commit)",
        "Bash(git commit *)",
        "Bash(git push)",
        "Bash(git push *)",
    ]
    for action, command in ACTION_COMMANDS.items():
        assert ask_commands([action]) == [f"Bash({command})", f"Bash({command} *)"]


def test_ask_commands_unknown_action_raises() -> None:
    """Same error contract as build_ir: an unknown action raises
    ConductError naming $.conduct.ask, not a bare KeyError (Task 3
    carry-over fix from the Task 1 review)."""
    with pytest.raises(ConductError, match=r"\$\.conduct\.ask.*rebase"):
        ask_commands(["rebase"])


def test_unknown_ask_action_raises(minimal_profile: dict) -> None:
    """An unknown conduct.ask value is a profile error named at
    $.conduct.ask, not a silent rule."""
    profile = conduct_profile(minimal_profile, ask=["rebase"])
    with pytest.raises(ConductError, match=r"\$\.conduct\.ask.*rebase"):
        build_ir(profile, version=VERSION)


def test_unknown_harness_raises(minimal_profile: dict) -> None:
    """An unknown harness is a profile error named at $.harnesses, not a
    bare KeyError from the RULE_MECHANISM lookup (final review, Minor)."""
    profile = conduct_profile(minimal_profile, harnesses=["codex"])
    with pytest.raises(ConductError, match=r"\$\.harnesses.*codex"):
        build_ir(profile, version=VERSION)
