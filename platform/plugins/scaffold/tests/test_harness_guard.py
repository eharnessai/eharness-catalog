"""Init guard for harness outputs and the adapter warning (Task 12).

``write_manifest`` must never overwrite a file the client wrote by hand at
a harness output path (``.claude/agents/scaffold-*.md``, snippets
``.scaffold/harness/<harness>.md``): a hand-written file there carries no
``scaffold: generated`` marker, so init refuses with a ManifestError
BEFORE any file is written. A previous generation's own file (marker
present) is overwritten as usual -- init over its own output is not a
conflict. ``harness_warnings`` is the pure adapter warning: Claude Code
enabled without the claude-shim target (or with a human target_skips
entry for it) means the agent rules are invisible to Claude Code.
"""

import pytest

from conftest import ADAPTER_VERSION, minimal_profile, with_lead_only

from conftest import minimal_profile, with_lead_only
from generators.harness import harness_warnings
from generators.manifest import ManifestError, write_manifest
from generators.render import TEMPLATE_VERSION, render_all


AGENT_PATH = ".claude/agents/scaffold-lead.md"
SNIPPET_PATH = ".scaffold/harness/claude-code.md"

# The marker line a previous generation leaves in its own files (an old
# template_version on purpose: the guard checks the marker, not the
# version, so init over its own output stays the normal upgrade path).
OLD_GENERATED = (
    "<!-- scaffold: generated v0.0.1 from harness/agent.j2; "
    "ручные правки обнаруживаются на update -->\nстарое тело от прошлой генерации\n"
)


def _claude_profile(minimal_profile: dict) -> dict:
    return with_lead_only(minimal_profile, harnesses=["claude-code"])


def test_init_does_not_overwrite_hand_written_agent_file(tmp_path, minimal_profile):
    root = tmp_path / "client"
    root.mkdir()
    agent = root / ".claude" / "agents" / "scaffold-lead.md"
    agent.parent.mkdir(parents=True)
    agent.write_text("mine", encoding="utf-8")
    profile = _claude_profile(minimal_profile)
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    with pytest.raises(ManifestError, match="scaffold-lead.md"):
        write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    assert (root / ".claude/agents/scaffold-lead.md").read_text(encoding="utf-8") == "mine"
    assert not (root / "AGENTS.md").exists()
    # Nothing at all written on error: no manifest, no other generated file.
    assert not (root / "scaffold.manifest.yaml").exists()
    assert not (root / ".scaffold").exists()
    assert sorted(str(p.relative_to(root)) for p in root.rglob("*")) == [
        ".claude",
        ".claude/agents",
        ".claude/agents/scaffold-lead.md",
    ]


def test_init_does_not_overwrite_hand_written_snippet(tmp_path, minimal_profile):
    root = tmp_path / "client"
    root.mkdir()
    snippet = root / ".scaffold" / "harness" / "claude-code.md"
    snippet.parent.mkdir(parents=True)
    snippet.write_text("мой конспект по Claude Code", encoding="utf-8")
    profile = _claude_profile(minimal_profile)
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    with pytest.raises(ManifestError, match=r"\.scaffold/harness/claude-code\.md"):
        write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    # Byte-identical: the guard fired before any write.
    assert (
        snippet.read_bytes()
        == "мой конспект по Claude Code".encode("utf-8")
    )
    assert not (root / "AGENTS.md").exists()


def test_init_overwrites_own_generated_agent_file(tmp_path, minimal_profile):
    root = tmp_path / "client"
    root.mkdir()
    agent = root / ".claude" / "agents" / "scaffold-lead.md"
    agent.parent.mkdir(parents=True)
    agent.write_text(OLD_GENERATED, encoding="utf-8")
    profile = _claude_profile(minimal_profile)
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    assert (
        (root / ".claude/agents/scaffold-lead.md").read_text(encoding="utf-8")
        == rendered[AGENT_PATH]
    )


def test_harness_guard_fires_before_adopt_snapshot(tmp_path, minimal_profile):
    # Mixed scenario: a hand-written AGENTS.md (adopt handover applies) AND
    # a hand-written agent file. The harness guard runs before the adopt
    # snapshot, so no .scaffold/preserved/AGENTS.orig.md is written when it
    # fires (ruling 1: nothing may be written on the harness guard).
    root = tmp_path / "client"
    root.mkdir()
    (root / "AGENTS.md").write_text(
        "# мои правила\n- не трогать vendor\n", encoding="utf-8"
    )
    agent = root / ".claude" / "agents" / "scaffold-lead.md"
    agent.parent.mkdir(parents=True)
    agent.write_text("mine", encoding="utf-8")
    profile = _claude_profile(minimal_profile)  # meta.mode уже adopt
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    with pytest.raises(ManifestError, match="scaffold-lead.md"):
        write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    assert (root / ".claude/agents/scaffold-lead.md").read_text(
        encoding="utf-8"
    ) == "mine"
    assert not (root / ".scaffold" / "preserved" / "AGENTS.orig.md").exists()


def test_claude_code_without_shim_warns(minimal_profile):
    assert any(
        "claude-shim" in w
        for w in harness_warnings(dict(minimal_profile, harnesses=["claude-code"]))
    )
    p = dict(
        minimal_profile,
        harnesses=["claude-code"],
        targets=[*minimal_profile["targets"], "claude-shim"],
    )
    # Shim active: the shim warning is gone (the stop-hook warning is a
    # separate, data-driven warning — see test_stop_hook_warning_names_...).
    assert not any("claude-shim" in w for w in harness_warnings(p))


def test_harness_warnings_other_cases(minimal_profile):
    # No harnesses / no claude-code -> nothing to warn about.
    assert harness_warnings(minimal_profile) == []
    assert harness_warnings(dict(minimal_profile, harnesses=["kilo"])) == []
    # claude-shim in targets but skipped by a human target_skips entry:
    # still an inactive shim, still the warning.
    p = dict(
        minimal_profile,
        harnesses=["claude-code"],
        targets=[*minimal_profile["targets"], "claude-shim"],
        target_skips=[{"target": "claude-shim", "reason": "не нужен"}],
    )
    assert any("claude-shim" in w for w in harness_warnings(p))


def test_stop_hook_warning_names_rendering_harness(minimal_profile):
    # Design 8: the report warns that the Stop hook executes the repo's
    # build/test commands on every developer's machine. One warning per
    # enabled harness whose stop-hook snippet actually renders (snippet
    # delivery + build/test commands present); harnesses without the
    # capability (kilo/opencode) or the commands get none.
    cc = dict(minimal_profile, harnesses=["claude-code"])
    warnings = harness_warnings(cc)
    assert any(
        "stop-hook" in w and "claude-code" in w and "на машине каждого разработчика" in w
        for w in warnings
    )
    # With both harnesses enabled, only claude-code's snippet renders —
    # exactly one stop-hook warning, and it names its harness.
    both = harness_warnings(dict(minimal_profile, harnesses=["claude-code", "kilo"]))
    stop_hook = [w for w in both if "stop-hook" in w]
    assert len(stop_hook) == 1 and "claude-code" in stop_hook[0]
    # No commands -> no snippet -> no warning.
    no_commands = dict(minimal_profile, harnesses=["claude-code"])
    no_commands["stack"] = {**no_commands["stack"], "commands": {}}
    assert not any("stop-hook" in w for w in harness_warnings(no_commands))


def test_stop_hook_warning_suppressed_under_mvp_readiness(minimal_profile):
    # readiness: mvp renders no snippets at all (render_snippets -> {}),
    # so a stop-hook warning about a snippet that will never exist is noise.
    mvp = with_lead_only(minimal_profile, harnesses=["claude-code"],
                         readiness="mvp")
    assert not any("stop-hook" in w for w in harness_warnings(mvp))
    # The same profile under the default readiness does warn.
    standard = with_lead_only(minimal_profile, harnesses=["claude-code"])
    assert any("stop-hook" in w for w in harness_warnings(standard))
