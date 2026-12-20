"""Agent definition files (Task 10): one shared template, per-runtime
frontmatter.

``render_harness`` (generators/harness.py) renders exactly the files
``agent_file_paths(profile)`` names: for every harness whose ``agents``
delivery is ``file`` one file per orchestration role, plus the lead file in
``lead-only`` mode when ``lead_no_write`` delivers by file. Under
``readiness: mvp`` nothing renders and one skip record names the harness
outputs directory. ``render_all`` wraps each file with the marker + provenance
right after the YAML frontmatter (the T16 mechanism).
"""

import pytest

from conftest import ADAPTER_VERSION, client_repo, with_lead_only

from conftest import client_repo, with_lead_only
from generators.enforce import render_check_script
from generators.harness import AGENT_DIR, AGENT_PREFIX
from generators.manifest import update
from generators.paths import CHECK_SCRIPT_NAME
from generators.render import TEMPLATE_VERSION, RenderError, render_all, render_skips



def _agent_paths(harnesses, roles, lead):
    return {f"{AGENT_DIR[h]}/{AGENT_PREFIX}{r}.md" for h in harnesses for r in (*roles, *(("lead",) if lead else ()))}


def test_agent_files_per_harness(minimal_profile):
    r = render_all(with_lead_only(minimal_profile, harnesses=["claude-code", "opencode", "kilo"]), {}, TEMPLATE_VERSION)
    assert {k for k in r if "/agents/" in k} == _agent_paths(
        ["claude-code", "opencode", "kilo"], ["docs-reader", "implementer", "reviewer"], lead=True)


def test_no_lead_file_in_single_mode(minimal_profile):
    r = render_all(dict(minimal_profile, harnesses=["claude-code"]), {}, TEMPLATE_VERSION)
    assert ".claude/agents/scaffold-lead.md" not in r
    assert ".claude/agents/scaffold-implementer.md" in r


def test_agent_file_frontmatter_then_marker(minimal_profile):
    r = render_all(with_lead_only(minimal_profile, harnesses=["claude-code"]), {}, TEMPLATE_VERSION)
    lines = r[".claude/agents/scaffold-docs-reader.md"].splitlines()
    assert lines[0] == "---" and lines[1] == "name: scaffold-docs-reader"
    end = lines.index("---", 1)
    assert f"scaffold: generated v{TEMPLATE_VERSION}" in lines[end + 1]
    assert "single-source" in lines[end + 2]


@pytest.mark.parametrize("harness,needle", [
    ("claude-code", "tools: Read, Grep, Glob"),
    ("opencode", "edit: deny"),
    ("kilo", "edit: deny"),
])
def test_read_only_role_denies_write(minimal_profile, harness, needle):
    r = render_all(with_lead_only(minimal_profile, harnesses=[harness]), {}, TEMPLATE_VERSION)
    assert needle in r[f"{AGENT_DIR[harness]}/scaffold-docs-reader.md"]


def _frontmatter(text):
    """Parsed YAML frontmatter of a generated agent file."""
    import yaml

    lines = text.splitlines()
    assert lines[0] == "---"
    return yaml.safe_load("\n".join(lines[1:lines.index("---", 1)]))


def test_lead_file_gets_primary_mode_and_denies(minimal_profile):
    r = render_all(with_lead_only(minimal_profile, harnesses=["opencode"]), {}, TEMPLATE_VERSION)
    content = r[".opencode/agents/scaffold-lead.md"]
    assert "mode: primary" in content
    assert _frontmatter(content)["permission"] == {"edit": "deny", "write": "deny", "bash": "deny"}


def test_opencode_permission_is_singular_map(minimal_profile):
    """Fork 1.18.29-crpt.53 (probe-4a, docs/evals/orchestration-cost.md): the
    ``permissions:`` list of {action, resource, effect} is not honoured and
    blocks scaffold-lead from starting; the singular ``permission:`` map is —
    a deny removes the tool. No list form may reach an opencode agent file."""
    r = render_all(with_lead_only(minimal_profile, harnesses=["opencode"]), {}, TEMPLATE_VERSION)
    for role in ("lead", "docs-reader", "reviewer", "implementer"):
        fm = _frontmatter(r[f".opencode/agents/scaffold-{role}.md"])
        text = r[f".opencode/agents/scaffold-{role}.md"]
        assert "permissions" not in text.split("---", 2)[1], role
        assert "action:" not in text and '"shell"' not in text, role
        if role == "implementer":
            assert "permission" not in fm
        else:
            assert set(fm["permission"]) == ({"edit", "write", "bash"} if role == "lead"
                                             else {"edit", "write", "bash", "task"})
            assert set(fm["permission"].values()) == {"deny"}


def test_dsh_renders_no_agent_files(minimal_profile):
    r = render_all(with_lead_only(minimal_profile, harnesses=["dsh"]), {}, TEMPLATE_VERSION)
    assert not [k for k in r if "/agents/" in k]


def test_mvp_skips_harness_outputs(minimal_profile):
    p = with_lead_only(minimal_profile, harnesses=["claude-code"], readiness="mvp")
    r = render_all(p, {}, TEMPLATE_VERSION)
    assert not [k for k in r if "/agents/" in k]
    assert any(rec["path"] == ".scaffold/harness/" for rec in render_skips(p))


def test_render_all_fails_loud_on_agent_path_divergence(monkeypatch, minimal_profile):
    # Final-review finding: a divergence between render_harness output and
    # agent_file_paths(profile) must never silently drop an agent file while
    # AGENTS.md still lists it — RenderError naming both sets.
    import generators.render as render_module

    profile = with_lead_only(minimal_profile, harnesses=["claude-code"])
    expected = render_module.agent_file_paths(profile)

    def _short_render(env, ctx):
        out = dict(_original(env, ctx))
        out.pop(expected[-1]["path"])
        return out

    _original = render_module.render_harness
    monkeypatch.setattr(render_module, "render_harness", _short_render)
    with pytest.raises(RenderError, match="scaffold-lead.md"):
        render_all(profile, {}, TEMPLATE_VERSION)
    monkeypatch.setattr(render_module, "render_harness", _original)

    # An extra file render_harness did not expect diverges the same way.
    def _extra_render(env, ctx):
        out = dict(_original(env, ctx))
        out[".claude/agents/scaffold-ghost.md"] = "---\nname: scaffold-ghost\n---\n"
        return out

    monkeypatch.setattr(render_module, "render_harness", _extra_render)
    with pytest.raises(RenderError, match="scaffold-ghost.md"):
        render_all(profile, {}, TEMPLATE_VERSION)


def test_out_of_enum_role_fails_as_render_error(minimal_profile):
    # Final-review finding: a role name outside the closed enum (no role
    # body template) surfaces as RenderError naming the role, not a raw
    # jinja2 TemplateNotFound mid-include.
    p = dict(minimal_profile, harnesses=["claude-code"])
    p["orchestration"] = {"mode": "single", "roles": ["docs-reader", "methodolog"]}
    with pytest.raises(RenderError, match="methodolog"):
        render_all(p, {}, TEMPLATE_VERSION)


def test_update_from_old_profile_adds_harness_files_as_proposed(tmp_path, minimal_profile):
    root, _rendered = client_repo(tmp_path, dict(minimal_profile))
    new = with_lead_only(dict(minimal_profile), harnesses=["claude-code"])
    fresh = render_all(new, {}, TEMPLATE_VERSION)
    fresh[CHECK_SCRIPT_NAME] = render_check_script(TEMPLATE_VERSION)
    report = update(str(root), fresh, new, ADAPTER_VERSION, TEMPLATE_VERSION)
    assert ".claude/agents/scaffold-implementer.md" in {a.path for a in report.proposed}
    assert not (root / ".claude/agents/scaffold-implementer.md").exists()
    assert "AGENTS.md" in {a.path for a in report.updated}
    assert report.conflicts == []


# ── Additional contract checks (frontmatter shape per harness) ───────────────


def test_lead_kilo_gets_task_allow(minimal_profile):
    r = render_all(with_lead_only(minimal_profile, harnesses=["kilo"]), {}, TEMPLATE_VERSION)
    content = r[".kilo/agents/scaffold-lead.md"]
    assert "task: allow" in content
    assert "read: allow" in content


def test_implementer_has_no_write_denials(minimal_profile):
    """The implementer is the writing role: no tool allowlist, no permission
    denials — its scope is the task card's write_scope, not the frontmatter."""
    r = render_all(with_lead_only(minimal_profile, harnesses=["claude-code", "opencode", "kilo"]), {}, TEMPLATE_VERSION)
    for path in (".claude/agents/scaffold-implementer.md",
                 ".opencode/agents/scaffold-implementer.md",
                 ".kilo/agents/scaffold-implementer.md"):
        content = r[path]
        assert "tools:" not in content
        assert "deny" not in content


def test_role_model_rendered_when_set(minimal_profile):
    p = with_lead_only(
        minimal_profile,
        harnesses=["claude-code"],
        models={"docs-reader": "claude-sonnet-4-5"},
    )
    r = render_all(p, {}, TEMPLATE_VERSION)
    assert 'model: "claude-sonnet-4-5"' in r[".claude/agents/scaffold-docs-reader.md"]
    assert "model:" not in r[".claude/agents/scaffold-implementer.md"]


def test_summary_lines_reach_role_bodies(minimal_profile):
    p = with_lead_only(minimal_profile, harnesses=["claude-code"], summary_lines=17)
    r = render_all(p, {}, TEMPLATE_VERSION)
    for role in ("docs-reader", "implementer", "reviewer"):
        assert "17 строк" in r[f".claude/agents/scaffold-{role}.md"]
