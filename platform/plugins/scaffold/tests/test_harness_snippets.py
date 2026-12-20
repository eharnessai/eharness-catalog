"""Harness snippets (Task 11): ready-to-paste config fragments per runtime.

The generator never writes a runtime's own config file (`.claude/settings.json`,
`opencode.json`, `.kilo/kilo.jsonc`, the user-level DSH profile) — it renders
`.scaffold/harness/<harness>.md` with fenced JSON fragments the human pastes.
Which fragments a snippet carries follows only the capability table
(`HARNESS_CAPABILITIES[harness][cap]["delivery"] == "snippet"`) and the data
(`deny_zones`, `orchestration_mode`, `stack_build`/`stack_test`); a harness
with no applicable fragment produces no file at all. Under `readiness: mvp`
nothing renders (the `.scaffold/harness/` skip record already covers it).
"""

import pytest

from conftest import _fenced_json, _with_machine_deny, with_lead_only
from generators.enforce import snippet_capabilities_map
from generators.render import TEMPLATE_VERSION, RenderError, render_all


def test_path_deny_snippet_per_harness(minimal_profile):
    r = render_all(_with_machine_deny(minimal_profile), {}, TEMPLATE_VERSION)
    cc = _fenced_json(r[".scaffold/harness/claude-code.md"])
    # Conduct Task 3 (fact check 3): Edit(path) covers every built-in
    # file-editing tool, a Write(path) rule matches nothing — the Write
    # entries are gone for every profile.
    assert {"permissions": {"deny": ["Edit(./vendor/**)"]}} in cc
    assert "Write(" not in r[".scaffold/harness/claude-code.md"]
    oc = _fenced_json(r[".scaffold/harness/opencode.md"])
    # same singular ``permission`` map as the agent files (probe-4a); the
    # per-path form in opencode.json itself was not probed — the cell stays docs-only
    assert any(b["permission"]["edit"] == {"vendor/*": "deny"} for b in oc)
    kc = _fenced_json(r[".scaffold/harness/kilo.md"])
    assert any("vendor/*" in b["permission"]["edit"] for b in kc)


def test_no_machine_deny_zones_no_snippet(minimal_profile):
    r = render_all(dict(minimal_profile, harnesses=["opencode"]), {}, TEMPLATE_VERSION)
    assert ".scaffold/harness/opencode.md" not in r


def test_zone_paths_normalized_and_unsafe_rejected(minimal_profile):
    assert "Edit(./vendor/**)" in render_all(_with_machine_deny(minimal_profile, "./vendor/"), {}, TEMPLATE_VERSION)[".scaffold/harness/claude-code.md"]
    for bad in ("../x", "/abs", "."):
        with pytest.raises(RenderError, match=bad):
            render_all(_with_machine_deny(minimal_profile, bad), {}, TEMPLATE_VERSION)


def test_degenerate_dot_zone_rejected(minimal_profile):
    # "." normalizes to the empty glob (Edit(././**)) — the same loud
    # rejection as the other unsafe paths, never a deny-everything rule.
    with pytest.raises(RenderError) as excinfo:
        render_all(_with_machine_deny(minimal_profile, "./."), {}, TEMPLATE_VERSION)
    assert "'./.'" in str(excinfo.value)
    assert "небезопасный путь" in str(excinfo.value)


def test_tojson_keeps_hook_command_readable(minimal_profile):
    # Final-review finding: the env-level json.dumps policy (no HTML-safe
    # escaping, insertion order kept) — the ready-to-paste hook command
    # reads literally, not as 1&2.
    r = render_all(dict(minimal_profile, harnesses=["claude-code"]), {}, TEMPLATE_VERSION)
    assert (
        "go build ./... 1>&2 && go test ./... 1>&2 || exit 2"
        in r[".scaffold/harness/claude-code.md"]
    )
    assert "\\u0026" not in r[".scaffold/harness/claude-code.md"]


def test_snippet_capabilities_map_matches_rendered_gate(minimal_profile):
    # The CI script's baked SNIPPET_CAPABILITIES (generators.enforce.
    # snippet_capabilities_map) must be exactly the capability table's
    # snippet-delivery gate (plus opencode's lead_no_write exception) — the
    # map answers "which declared-mandatory capabilities belong to the
    # snippet", the renderer answers "which fragments have data", so the
    # rendered headings may be a subset (conduct Task 3: claude-code's
    # stage_gates/kernel_verdict/subagent_scope are snippet cells but
    # render only with the conduct opt-in; kernel_verdict rides the
    # stage_gates fragment and never carries its own heading). Whatever
    # renders must stay inside the map, and the map must name stage_gates
    # under claude-code.
    from generators.harness import CAPABILITIES, HARNESS_CAPABILITIES

    profile = with_lead_only(
        _with_machine_deny(minimal_profile),
        harnesses=["claude-code", "opencode", "kilo", "dsh"],
    )
    r = render_all(profile, {}, TEMPLATE_VERSION)
    for harness, caps in snippet_capabilities_map().items():
        expected = [
            cap for cap in CAPABILITIES
            if HARNESS_CAPABILITIES[harness][cap]["delivery"] == "snippet"
        ]
        if harness == "opencode" and "lead_no_write" not in expected:
            expected.append("lead_no_write")
        assert caps == expected, (harness, caps)
        snippet = r[f".scaffold/harness/{harness}.md"]
        rendered = {
            line[3:].strip()
            for line in snippet.splitlines()
            if line.startswith("## ")
        }
        assert rendered <= set(caps), (harness, rendered, caps)
    assert "stage_gates" in snippet_capabilities_map()["claude-code"]


def test_stop_hook_snippet_uses_profile_commands(minimal_profile):
    r = render_all(dict(minimal_profile, harnesses=["claude-code"]), {}, TEMPLATE_VERSION)
    hook = [b for b in _fenced_json(r[".scaffold/harness/claude-code.md"]) if "hooks" in b][0]
    assert hook["hooks"]["Stop"][0]["hooks"][0]["command"] == "go build ./... 1>&2 && go test ./... 1>&2 || exit 2"


def test_lead_default_agent_snippet_only_in_lead_only(minimal_profile):
    single = render_all(dict(minimal_profile, harnesses=["opencode"]), {}, TEMPLATE_VERSION)
    assert ".scaffold/harness/opencode.md" not in single
    lead = render_all(with_lead_only(minimal_profile, harnesses=["opencode"]), {}, TEMPLATE_VERSION)
    assert {"default_agent": "scaffold-lead"} in _fenced_json(lead[".scaffold/harness/opencode.md"])


def test_dsh_snippet_names_user_profile(minimal_profile):
    r = render_all(with_lead_only(minimal_profile, harnesses=["dsh"]), {}, TEMPLATE_VERSION)
    snippet = r[".scaffold/harness/dsh.md"]
    assert "cordis.patch.yml" in snippet
    # Task-14 ruling: the only dsh fragment is the stop hook, shaped as TWO
    # files — the Claude Code-format hooks file and the `- insert:` profile
    # patch row for @deepseek-ai/dsh-hooks-claude-code with configPath.
    blocks = _fenced_json(snippet)
    assert len(blocks) == 1
    fragment = blocks[0]
    assert fragment["hooks_file"]["hooks"]["Stop"][0]["hooks"][0]["command"] == (
        "go build ./... 1>&2 && go test ./... 1>&2 || exit 2"
    )
    row = fragment["profile_patch"]["insert"]
    assert row["name"] == "@deepseek-ai/dsh-hooks-claude-code"
    assert row["config"]["configPath"]
    # The tag provenance / unverified note is in the snippet text.
    assert "dsh-v0.2.0-rc.1" in snippet
