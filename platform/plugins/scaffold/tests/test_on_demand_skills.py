"""Tests for the on-demand skills pack (T19): opt-in skeletons at
.agents/skills/<name>/SKILL.md from profile `on_demand_skills`, gated by
"on-demand-skills" in targets. Procedures live in skills, not in the
always-on context — the generator ships the form only (empty checklists),
never invented release/migration procedures.

Verify (plan): every skeleton parses as Agent Skills frontmatter —
``yaml.safe_load`` over the `---` block, non-empty name+description.
"""

import re
from pathlib import Path

import pytest

from conftest import ADAPTER_VERSION
import yaml
from jsonschema import Draft7Validator

from generators.manifest import read_manifest, update, write_manifest
from generators.profile_loader import save_profile
from generators.render import (
    AGENT_SKILLS_NAME_LIMIT,
    AGENTS_MD_PATH,
    ON_DEMAND_SKILLS_TARGET,
    SKILLS_DIR,
    TEMPLATE_VERSION,
    RenderError,
    agent_skill_name,
    navigation_snippet,
    render_all,
    render_skips,
)


SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"

BOTH_SKILLS = ("release", "db-migration")

RELEASE_PATH = f"{SKILLS_DIR}/release/SKILL.md"
DB_MIGRATION_PATH = f"{SKILLS_DIR}/db-migration/SKILL.md"


def _skills_profile(minimal_profile: dict, *skills: str) -> dict:
    return {
        **minimal_profile,
        "targets": [*minimal_profile["targets"], ON_DEMAND_SKILLS_TARGET],
        "on_demand_skills": list(skills),
    }


def _render(minimal_profile: dict, *skills: str) -> dict[str, str]:
    return render_all(_skills_profile(minimal_profile, *skills), {}, TEMPLATE_VERSION)


def _split_frontmatter(content: str) -> tuple[dict, list[str]]:
    """(parsed frontmatter, body lines): `---` must be line 1 (Agent Skills
    parsers), body starts right after the closing `---`."""
    lines = content.splitlines()
    assert lines[0] == "---", "frontmatter must start on line 1"
    end = next(i for i in range(1, len(lines)) if lines[i] == "---")
    return yaml.safe_load("\n".join(lines[1:end])), lines[end + 1 :]


# ── Golden renders: form, not procedure ──────────────────────────────────────


@pytest.mark.parametrize("skill", BOTH_SKILLS)
def test_skill_skeleton_golden(minimal_profile: dict, skill: str) -> None:
    content = _render(minimal_profile, skill)[f"{SKILLS_DIR}/{skill}/SKILL.md"]
    frontmatter, body = _split_frontmatter(content)
    # Agent Skills frontmatter: name composed from the repo slug, one-line
    # description stub — both non-empty (the plan's verify point).
    assert frontmatter["name"] == f"minimal-client-{skill}"
    assert frontmatter["description"].strip()
    # Marker + single-source header right after the closing `---`
    # (frontmatter-first constraint, T16 mechanism).
    assert body[0].startswith(
        f"<!-- scaffold: generated v{TEMPLATE_VERSION} from skill-skeleton.j2"
    )
    assert body[1].startswith("<!-- single-source:")
    body_text = "\n".join(body)
    for section in ("## Preconditions", "## Steps", "## Verification", "## Rollback"):
        assert section in body_text
    # Empty checklists under every heading; no invented procedure steps.
    assert body_text.count("- [ ] ") == 4
    assert "TODO" not in body_text


def test_skill_name_is_agent_skills_kebab(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile, *BOTH_SKILLS)
    for path in (RELEASE_PATH, DB_MIGRATION_PATH):
        frontmatter, _body = _split_frontmatter(rendered[path])
        name = frontmatter["name"]
        assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name)
        assert len(name) <= AGENT_SKILLS_NAME_LIMIT


def test_skill_name_length_breaks_loud(minimal_profile: dict) -> None:
    """A repo slug that pushes the composed name over the Agent Skills cap
    is a RenderError naming the fix — not a skeleton the vendor tooling
    rejects later."""
    profile = _skills_profile(minimal_profile, "release")
    profile = {
        **profile,
        "meta": {**profile["meta"], "name": "a" * AGENT_SKILLS_NAME_LIMIT},
    }
    with pytest.raises(RenderError, match="Agent Skills"):
        render_all(profile, {}, TEMPLATE_VERSION)


def test_agent_skill_name_rejects_empty_slug(minimal_profile: dict) -> None:
    profile = {**minimal_profile, "meta": {**minimal_profile["meta"], "name": "!!!"}}
    with pytest.raises(RenderError, match="Agent Skills"):
        agent_skill_name(profile, "release")


def test_skills_are_deterministic(minimal_profile: dict) -> None:
    first = _render(minimal_profile, *BOTH_SKILLS)
    second = _render(minimal_profile, *BOTH_SKILLS)
    for path in (RELEASE_PATH, DB_MIGRATION_PATH):
        assert first[path] == second[path]


# ── Opt-in / off ─────────────────────────────────────────────────────────────


def test_absent_without_optin(minimal_profile: dict) -> None:
    """No target, no list — no files and no skip records (claude-shim
    semantics; OPTIONAL_TARGETS gate reused)."""
    rendered = render_all(minimal_profile, {}, TEMPLATE_VERSION)
    for path in (RELEASE_PATH, DB_MIGRATION_PATH):
        assert path not in rendered
    skip_paths = {rec["path"] for rec in render_skips(minimal_profile)}
    for path in (RELEASE_PATH, DB_MIGRATION_PATH):
        assert path not in skip_paths


def test_optin_with_empty_list_skipped_with_reason(minimal_profile: dict) -> None:
    """Target on but `on_demand_skills` empty — a skip record beats a
    silent no-op (scoped-rules empty-globs precedent)."""
    profile = {
        **minimal_profile,
        "targets": [*minimal_profile["targets"], ON_DEMAND_SKILLS_TARGET],
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert RELEASE_PATH not in rendered
    reasons = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert "on_demand_skills пуст" in reasons[f"{SKILLS_DIR}/"]


def test_optin_renders_without_skip_record(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile, *BOTH_SKILLS)
    for path in (RELEASE_PATH, DB_MIGRATION_PATH):
        assert path in rendered
    skip_paths = {
        rec["path"] for rec in render_skips(_skills_profile(minimal_profile, *BOTH_SKILLS))
    }
    for path in (RELEASE_PATH, DB_MIGRATION_PATH):
        assert path not in skip_paths


def test_target_skips_removes_skills(minimal_profile: dict) -> None:
    profile = _skills_profile(minimal_profile, *BOTH_SKILLS)
    profile = {
        **profile,
        "target_skips": [
            {"target": ON_DEMAND_SKILLS_TARGET, "reason": "процедуры ведём в вики"},
        ],
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    for path in (RELEASE_PATH, DB_MIGRATION_PATH):
        assert path not in rendered
    reasons = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    for path in (RELEASE_PATH, DB_MIGRATION_PATH):
        assert reasons[path] == "процедуры ведём в вики"


# ── AGENTS.md Skills section (T28): pointer to generated skills ──────────────


def _agents_md(minimal_profile: dict, *skills: str) -> str:
    profile = _skills_profile(minimal_profile, *skills) if skills else minimal_profile
    return render_all(profile, {}, TEMPLATE_VERSION)[AGENTS_MD_PATH]


def _skills_section(content: str) -> str:
    """Rendered AGENTS.md text between `## Skills` and the next `## `."""
    return content.split("## Skills", 1)[1].split("\n## ", 1)[0]


def test_agents_md_skills_section_golden(minimal_profile: dict) -> None:
    """With generated on-demand skills, AGENTS.md carries a `## Skills`
    section right after Navigation: the pointer sentence (procedures live
    in skills, not in context) plus one line per skill — path in the T19
    form and a one-sentence purpose stub (the T19 skeleton's description
    form duplicated, never invented content)."""
    content = _agents_md(minimal_profile, *BOTH_SKILLS)
    assert content.index("## Navigation") < content.index("## Skills")
    section = _skills_section(content)
    assert "Процедуры живут в скиллах" in section
    assert "по имени" in section
    assert (
        f"- `{SKILLS_DIR}/release/SKILL.md` — скилл «release»: "
        "процедура; описание применения — в самом скилле." in section
    )
    assert (
        f"- `{SKILLS_DIR}/db-migration/SKILL.md` — скилл «db-migration»: "
        "процедура; описание применения — в самом скилле." in section
    )
    assert section.count("процедура; описание применения") == len(BOTH_SKILLS)
    # Nothing else leaked into the section (compact: heading + N lines).
    assert section.count("\n- ") == len(BOTH_SKILLS)


def test_agents_md_without_skills_no_trace(minimal_profile: dict) -> None:
    """No skills generated — no `## Skills` section, not even the heading
    (T24 optional-sections precedent)."""
    content = _agents_md(minimal_profile)
    assert "## Skills" not in content


def test_agents_md_skills_section_respects_target_skips(
    minimal_profile: dict,
) -> None:
    """A human target_skip on the skills pack removes the files from the
    render — the Skills section disappears with them."""
    profile = _skills_profile(minimal_profile, *BOTH_SKILLS)
    profile = {
        **profile,
        "target_skips": [
            {"target": ON_DEMAND_SKILLS_TARGET, "reason": "процедуры ведём в вики"},
        ],
    }
    content = render_all(profile, {}, TEMPLATE_VERSION)[AGENTS_MD_PATH]
    assert "## Skills" not in content


def test_agents_md_skills_section_deterministic(minimal_profile: dict) -> None:
    first = _agents_md(minimal_profile, *BOTH_SKILLS)
    second = _agents_md(minimal_profile, *BOTH_SKILLS)
    assert first == second


# ── Augment navigation snippet carries the Skills pointers (fix round 1) ─────


def test_navigation_snippet_skills_section_golden(minimal_profile: dict) -> None:
    """In augment mode the AGENTS.md Skills section is lost with the
    preserved hand-written file — the snippet carries the same pointers:
    same gates as the render (linked files only), same line form."""
    snippet = navigation_snippet(_skills_profile(minimal_profile, *BOTH_SKILLS))
    assert "## Navigation" in snippet
    assert "## Skills" in snippet
    assert snippet.index("## Navigation") < snippet.index("## Skills")
    skills = snippet.split("## Skills", 1)[1]
    for skill in BOTH_SKILLS:
        assert (
            f"- `{SKILLS_DIR}/{skill}/SKILL.md` — скилл «{skill}»: "
            "процедура; описание применения — в самом скилле."
        ) in skills
    assert "Процедуры живут в скиллах" in skills


def test_navigation_snippet_without_skills_no_trace(minimal_profile: dict) -> None:
    """No skills rendered — the snippet stays Navigation-only, no empty
    Skills heading."""
    assert "## Skills" not in navigation_snippet(minimal_profile)


def test_navigation_snippet_skills_respects_target_skips(
    minimal_profile: dict,
) -> None:
    """A human target_skip on the skills pack removes the pointers from the
    snippet too (same gate set as the render)."""
    profile = _skills_profile(minimal_profile, "release")
    profile = {
        **profile,
        "target_skips": [
            {"target": ON_DEMAND_SKILLS_TARGET, "reason": "процедуры ведём в вики"},
        ],
    }
    assert "## Skills" not in navigation_snippet(profile)


def test_navigation_snippet_skills_deterministic(minimal_profile: dict) -> None:
    profile = _skills_profile(minimal_profile, *BOTH_SKILLS)
    assert navigation_snippet(profile) == navigation_snippet(profile)


# ── Manifest: per-skill entries, retire on list shrink, regenerate ──────────


def _client_repo(tmp_path, minimal_profile: dict, *skills: str):
    """A tmp client repo built through the init orchestration
    (save_profile -> render_all -> write_manifest LAST), with the
    skills-pack opt-in and the given on_demand_skills list."""
    root = tmp_path / "client"
    root.mkdir()
    profile = _skills_profile(minimal_profile, *skills)
    save_profile(profile, str(root))
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    return root, profile, rendered


def test_update_retires_skills_dropped_from_list(
    tmp_path, minimal_profile: dict
) -> None:
    """Shrinking on_demand_skills retires the dropped skill's manifest
    entry; the file stays on disk for a human to delete."""
    root, profile, rendered = _client_repo(tmp_path, minimal_profile, *BOTH_SKILLS)
    profile = {**profile, "on_demand_skills": ["release"]}
    fresh = _render(minimal_profile, "release")
    report = update(str(root), fresh, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    assert DB_MIGRATION_PATH in {a.path for a in report.retired}
    assert RELEASE_PATH not in {a.path for a in report.retired}
    manifest_paths = {e["path"] for e in read_manifest(str(root))["files"]}
    assert DB_MIGRATION_PATH not in manifest_paths
    assert RELEASE_PATH in manifest_paths
    assert (root / DB_MIGRATION_PATH).is_file()  # not deleted — human decides


def test_update_regenerates_skill_on_repo_rename(
    tmp_path, minimal_profile: dict
) -> None:
    """The frontmatter name embeds the repo slug — a meta.name change is a
    content change update must regenerate (manifest hash stays valid)."""
    root, profile, _rendered = _client_repo(tmp_path, minimal_profile, "release")
    renamed = {
        **profile,
        "meta": {**profile["meta"], "name": "renamed-client"},
    }
    fresh = render_all(renamed, {}, TEMPLATE_VERSION)
    frontmatter, _body = _split_frontmatter(fresh[RELEASE_PATH])
    assert frontmatter["name"] == "renamed-client-release"
    report = update(str(root), fresh, renamed, ADAPTER_VERSION, TEMPLATE_VERSION)
    assert RELEASE_PATH in {a.path for a in report.updated}
    on_disk = (root / RELEASE_PATH).read_text(encoding="utf-8")
    assert "renamed-client-release" in on_disk


def test_on_demand_skills_require_target_optin_in_schema(
    minimal_profile: dict,
) -> None:
    """Schema-level enforcement of the opt-in gate (T19): a non-empty
    on_demand_skills list without "on-demand-skills" in targets is rejected
    by the schema itself, not only by the render gate; with the opt-in (and
    with an empty list) the profile stays valid."""
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    # List without the opt-in: contradictory, rejected.
    without_optin = {**minimal_profile, "on_demand_skills": ["release"]}
    errors = list(validator.iter_errors(without_optin))
    assert errors, "expected on-demand-skills opt-in violation"
    # The violation is the targets/contains gate, not an unrelated keyword.
    assert any(err.validator in ("contains", "anyOf", "allOf") for err in errors)
    # With the opt-in: valid.
    validator.validate(_skills_profile(minimal_profile, "release"))
    # Empty list without the opt-in: no contradiction, valid.
    validator.validate({**minimal_profile, "on_demand_skills": []})
