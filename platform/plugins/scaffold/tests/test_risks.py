"""Golden tests for the risks one-model (T22): intake -> verdict -> triad.

The template mirrors the live ai/known-risks.md structure: an intake section
(docs/wiki/todo/risks/), thematic sections grouped by `area`, each risk as a
triad block (где проявится / последствие / как проверить) plus an optional
review_when bullet. The schema keeps symptom/cause/fix keys — the Russian
triad labels live in the template only.
"""

import yaml
import pytest
from jsonschema import Draft7Validator
from pathlib import Path

from generators.render import (
    RENDER_TARGETS,
    TEMPLATE_VERSION,
    RenderError,
    render_all,
)
from generators.manifest import update, write_manifest

SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"
RISKS_PATH = "ai/risks.md"

RISKS = [
    {
        "id": "E-001",
        "area": "Инфраструктура и деплой",
        "title": "vault CLI с хоста читает чужой Vault",
        "symptom": "vault kv get с хоста на проде",
        "cause": "403 / invalid token — ложный вывод «секрет сломан»",
        "fix": "читать только через kubectl exec vault-0",
        "status": "workaround",
        "review_when": "прод-Vault начнёт наружу",
    },
    {
        "id": "E-002",
        "symptom": "helm --set со значением с запятой",
        "cause": "значение рассыпается на части",
        "fix": "экранировать запятые",
        "status": "open",
    },
    {
        "id": "E-003",
        "area": "Инфраструктура и деплой",
        "symptom": "внешний LB флапает",
        "cause": "504 выглядит как отказ сервиса",
        "fix": "сравнить с kubectl port-forward",
        "status": "fixed",
    },
]


def _profile_with_risks(minimal_profile: dict) -> dict:
    return {**minimal_profile, "risks": RISKS}


def _render_risks(profile: dict) -> str:
    return render_all(profile, {}, TEMPLATE_VERSION)[RISKS_PATH]


def test_risks_with_new_fields_are_valid(minimal_profile: dict) -> None:
    """Full new-model risk entry (area/title/review_when) passes the profile
    schema; the old flat-table entry (no new fields) stays valid too."""
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    validator.validate(_profile_with_risks(minimal_profile))
    validator.validate({
        **minimal_profile,
        "risks": [{k: r[k] for k in ("id", "symptom", "cause", "fix", "status")}
                  for r in RISKS],
    })


def test_risks_golden_intake_section_and_triad(minimal_profile: dict) -> None:
    """Golden risks: intake section with the intake path, thematic sections
    grouped by area (alphabetical), triad labels — the live known-risks.md
    structure, not a table."""
    content = _render_risks(_profile_with_risks(minimal_profile))
    assert "## Как риск сюда попадает" in content
    assert "docs/wiki/todo/risks/<тема>.md" in content
    assert "вердикт" in content
    # No flat table left: triad renders as a block list, not markdown table.
    assert "| Symptom |" not in content and "| --- |" not in content
    # Thematic sections: risks without `area` land in "Прочее"; areas are
    # sorted (jinja groupby), profile order inside a section is preserved.
    sections = [line for line in content.splitlines() if line.startswith("## ")]
    assert sections == [
        "## Как риск сюда попадает",
        "## Инфраструктура и деплой",
        "## Прочее",
    ]
    assert content.index("### E-001") < content.index("### E-003") < content.index("### E-002")
    # Triad labels are Russian, mapped from schema keys symptom/cause/fix.
    assert "- **Где проявится:** vault kv get с хоста на проде" in content
    assert "- **Последствие:** 403 / invalid token — ложный вывод «секрет сломан»" in content
    assert "- **Как проверить:** читать только через kubectl exec vault-0" in content
    # Optional fields: title into the heading, review_when as fourth bullet
    # (only when present — E-002/E-003 have none).
    assert "### E-001 — vault CLI с хоста читает чужой Vault (workaround)" in content
    assert "- **Пересмотреть, когда:** прод-Vault начнёт наружу" in content
    assert content.count("**Пересмотреть, когда:**") == 1


def test_risks_empty_skeleton(minimal_profile: dict) -> None:
    """No risks: intake section stays (the process does not depend on
    entries), sections are replaced by a placeholder."""
    content = _render_risks({**minimal_profile, "risks": []})
    assert "## Как риск сюда попадает" in content
    assert "docs/wiki/todo/risks/" in content
    assert "рисков не зарегистрировано" in content
    assert "### E-" not in content


def test_incomplete_finding_fails_loud(minimal_profile: dict) -> None:
    """Fail-loud guard: a scan finding without the full key set fails naming
    the missing keys and the finding — findings seed the profile at the
    init gate, a silent drop would lose interview results (and an unclear
    StrictUndefined crash names the template, not the broken finding)."""
    with pytest.raises(RenderError) as exc:
        render_all(
            minimal_profile,
            {},
            TEMPLATE_VERSION,
            extra={"findings": [{"id": "E-009", "symptom": "s", "cause": "c"}]},
        )
    message = str(exc.value)
    assert "finding неполный" in message
    assert "fix" in message and "status" in message
    assert "E-009" in message
    # A complete finding renders without the profile's risks key.
    rendered = render_all(
        minimal_profile,
        {},
        TEMPLATE_VERSION,
        extra={
            "findings": [{
                "id": "E-010",
                "symptom": "s",
                "cause": "c",
                "fix": "f",
                "status": "open",
            }],
        },
    )
    assert "### E-010" in rendered[RISKS_PATH]


def test_risks_render_is_deterministic(minimal_profile: dict) -> None:
    """Same profile -> byte-identical ai/risks.md across renders (the
    update-is-empty-diff guarantee at the render level)."""
    profile = _profile_with_risks(minimal_profile)
    assert _render_risks(profile) == _render_risks(profile)


def _init_repo(root, profile: dict, rendered: dict[str, str]) -> None:
    write_manifest(str(root), rendered, profile, "0.1.0", TEMPLATE_VERSION)


def test_update_rerender_unchanged_profile_is_empty_diff(
    minimal_profile: dict, tmp_path
) -> None:
    """Update with an unchanged profile and fresh render: no conflicts, no
    updates — ai/risks.md is reported identical (Verify clause)."""
    profile = _profile_with_risks(minimal_profile)
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert RISKS_PATH in rendered
    _init_repo(tmp_path, profile, rendered)

    report = update(
        str(tmp_path), rendered, profile, "0.1.0", TEMPLATE_VERSION
    )
    assert not report.has_conflicts
    assert report.created == [] and report.updated == [] and report.proposed == []
    identical = {a.path for a in report.skipped if "identical" in a.reason}
    assert RISKS_PATH in identical


def test_update_overwrites_stale_template_render_without_conflict(
    minimal_profile, tmp_path
) -> None:
    """Migration path: the manifest records a pre-T22 flat-table render of
    ai/risks.md. The recorded hash matches the old content on disk (the file
    was generated, not hand-edited), so the new-model render simply
    overwrites it as `updated` — no conflict question, T22 brief clause."""
    profile = _profile_with_risks(minimal_profile)
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    old_flat_table = (
        "<!-- scaffold: generated v0.1.0 from risks.j2; "
        "ручные правки обнаруживаются на update -->\n"
        "\n"
        "# Known risks — client\n"
        "\n"
        "| ID | Symptom | Cause | Fix / workaround | Status |\n"
        "|---|---|---|---|---|\n"
        "| E-001 | s | c | f | open |\n"
    )
    _init_repo(tmp_path, profile, {**rendered, RISKS_PATH: old_flat_table})
    assert (tmp_path / RISKS_PATH).read_text(encoding="utf-8") == old_flat_table

    report = update(str(tmp_path), rendered, profile, "0.1.0", TEMPLATE_VERSION)
    assert not report.has_conflicts
    assert [a.path for a in report.updated] == [RISKS_PATH]
    assert (tmp_path / RISKS_PATH).read_text(encoding="utf-8") == rendered[RISKS_PATH]


def test_everything_still_renders_with_new_risks(minimal_profile: dict) -> None:
    """The risks model change must not disturb the other targets: the
    enriched profile still renders exactly the static target set plus the
    single-source map file."""
    rendered = render_all(_profile_with_risks(minimal_profile), {}, TEMPLATE_VERSION)
    # review.md is conditionally rendered (empty-data gate); this profile has
    # no process/review facts, so it is skipped from the set. conduct (0.5.0)
    # is opt-in: the fixture does not name the target.
    expected = (
        {path for path, _template in RENDER_TARGETS}
        | {".scaffold/README.md"}
    ) - {"ai/review.md", "ai/orchestration.md", "ai/conduct.md"}
    assert set(rendered) == expected


# ── Регламент-указатель без dangling-ссылок (T33) ────────────────────────────


def _opted_out(minimal_profile: dict) -> dict:
    targets = [t for t in (minimal_profile.get("targets") or []) if t != "workflow"]
    return {**minimal_profile, "targets": targets}


def test_intake_reglament_points_at_workflow_when_rendered(
    minimal_profile: dict,
) -> None:
    """Workflow rendered: the intake rule names ai/workflow.md — a real file
    of this render (the pre-T33 pointer «AGENTS.md (Navigation)» dangled:
    the generated Navigation is a bare link list, no регламент there)."""
    content = _render_risks(minimal_profile)
    assert "`ai/workflow.md`" in content
    assert "AGENTS.md` (Navigation)" not in content


def test_intake_reglament_no_reference_without_workflow(
    minimal_profile: dict,
) -> None:
    """Workflow not opted in: the reference is dropped entirely — pointing
    at a file the scaffold does not write would be the same dangle again."""
    content = _render_risks(_opted_out(minimal_profile))
    assert "Без вердикта задача не закрыта." in content
    assert "ai/workflow.md" not in content
    assert "AGENTS.md` (Navigation)" not in content


def test_intake_reglament_deterministic(minimal_profile: dict) -> None:
    assert _render_risks(minimal_profile) == _render_risks(minimal_profile)
    assert _render_risks(_opted_out(minimal_profile)) == _render_risks(
        _opted_out(minimal_profile)
    )
