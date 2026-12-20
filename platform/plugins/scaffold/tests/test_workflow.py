"""Golden tests for the workflow target (T21): pipeline scaffold.

``ai/workflow.md`` is a frame, not content: the stages table ships empty,
the lifecycle section carries TODO placeholders — the client's process is
filled in by a human at the interview, never invented by the generator.
Only the explicit-skip rule is static template text (adapter methodology).
The target is opt-in: it renders only with an explicit "workflow" in
profile targets; skip paths (missing opt-in, target_skips, readiness mvp)
reuse the S-4 mechanism.
"""

from pathlib import Path

import yaml
from jsonschema import Draft7Validator

from generators.render import TEMPLATE_VERSION, RENDER_TARGETS, render_all, render_skips

SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"
WORKFLOW_PATH = "ai/workflow.md"

# Фиксация результата (T29): free-form owner content — never invented defaults.
COMMIT_STYLE = (
    "conventional commits: type(scope): subject, повелительное наклонение"
)
ARTIFACT_POLICY = [
    "результат задачи — запись в docs/wiki/todo/<topic>.md",
    "переиспользуемый урок — в ai/risks.md (триада)",
]


def _render(profile: dict, path: str) -> str:
    return render_all(profile, {}, TEMPLATE_VERSION)[path]


def _opted_in(minimal_profile: dict) -> dict:
    """Profile with the workflow opt-in on (the fixture already carries it;
    make the dependency explicit for these tests)."""
    targets = minimal_profile.get("targets") or []
    if "workflow" in targets:
        return minimal_profile
    return {**minimal_profile, "targets": [*targets, "workflow"]}


def _opted_out(minimal_profile: dict) -> dict:
    targets = [t for t in (minimal_profile.get("targets") or []) if t != "workflow"]
    return {**minimal_profile, "targets": targets}


def test_scaffold_golden(minimal_profile: dict) -> None:
    """Empty profile -> the frame is a bare heading: sections with no data
    are not rendered (compact rule), no TODO markers, no invented process
    facts."""
    content = _render(_opted_in(minimal_profile), WORKFLOW_PATH)
    assert "# Workflow — " in content
    assert "## Конвейер" not in content  # no stages, no empty table
    assert "TODO" not in content
    assert "не выдумывает" not in content
    assert "## Жизненный цикл артефактов" not in content


def test_registered_in_all_maps(minimal_profile: dict) -> None:
    """One-registration contract: with the target in RENDER_TARGETS, the
    render picks it up together with the compact provenance header (T25 maps
    are validated by test_single_source.py); source pointers live in the
    map file."""
    content = _render(_opted_in(minimal_profile), WORKFLOW_PATH)
    assert content.splitlines()[0].startswith("<!-- scaffold: generated v")
    assert "from workflow.j2;" in content.splitlines()[0]
    assert content.splitlines()[1].startswith(
        "<!-- single-source: править профиль"
    )
    readme = render_all(_opted_in(minimal_profile), {}, TEMPLATE_VERSION)[
        ".scaffold/README.md"
    ]
    assert "(-> ai/build.md)" in readme
    assert "(-> ai/testing.md)" in readme


def test_optin_without_workflow_target(minimal_profile: dict) -> None:
    """Without "workflow" in targets the frame is not rendered and a skip
    record explains the opt-in (controller ruling T21 #1)."""
    profile = _opted_out(minimal_profile)
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert WORKFLOW_PATH not in rendered
    skips = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert "опт-ин" in skips[WORKFLOW_PATH]


def test_optin_with_workflow_target_renders(minimal_profile: dict) -> None:
    """With "workflow" in targets the frame renders and no skip record
    remains for it."""
    profile = _opted_in(minimal_profile)
    assert WORKFLOW_PATH in render_all(profile, {}, TEMPLATE_VERSION)
    skips = {rec["path"] for rec in render_skips(profile)}
    assert WORKFLOW_PATH not in skips


def test_target_skips_workflow(minimal_profile: dict) -> None:
    """target_skips: [workflow] removes the file from the render and records
    the human's reason verbatim, even with the opt-in on (S-4 mechanism,
    pinned for the new target)."""
    reason = "конвейер живёт в рукописном файле команды"
    profile = {
        **_opted_in(minimal_profile),
        "target_skips": [{"target": "workflow", "reason": reason}],
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert WORKFLOW_PATH not in rendered
    skips = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert skips[WORKFLOW_PATH] == reason


def test_readiness_mvp_skips_workflow(minimal_profile: dict) -> None:
    """MVP readiness renders only AGENTS.md + ai/module-index.md; the
    workflow frame is not part of the minimal set."""
    profile = {**_opted_in(minimal_profile), "readiness": "mvp"}
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert WORKFLOW_PATH not in rendered
    skips = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert "mvp" in skips[WORKFLOW_PATH]


def test_render_is_deterministic(minimal_profile: dict) -> None:
    """Same profile -> byte-identical workflow frame."""
    profile = _opted_in(minimal_profile)
    assert _render(profile, WORKFLOW_PATH) == _render(profile, WORKFLOW_PATH)


# ── Фиксация результата (T29): commit_style + artifact_policy ────────────────


def _with_fixation(minimal_profile: dict, **conventions_extra) -> dict:
    return {
        **_opted_in(minimal_profile),
        "conventions": {**minimal_profile["conventions"], **conventions_extra},
    }


def _fixation_section(content: str) -> str:
    """Rendered text between `## Фиксация результата` and the next `## `."""
    return content.split("## Фиксация результата", 1)[1].split("\n## ", 1)[0]


def test_fiksacia_golden_both_fields(minimal_profile: dict) -> None:
    """Both conventions set: the section sits after the pipeline (when the
    pipeline renders) and before the artifact lifecycle; commit_style
    renders as one line, artifact_policy as a list — verbatim from the
    profile."""
    profile = _with_fixation(
        minimal_profile,
        commit_style=COMMIT_STYLE,
        artifact_policy=ARTIFACT_POLICY,
    )
    profile = {**profile, "workflow": {"stages": STAGES, "lifecycle": LIFECYCLE}}
    content = _render(profile, WORKFLOW_PATH)
    assert (
        content.index("## Конвейер")
        < content.index("## Фиксация результата")
        < content.index("## Жизненный цикл артефактов")
    )
    section = _fixation_section(content)
    # Verbatim fidelity (fix round 1): no period appended by the template —
    # the owner's strings land as-is, double punctuation impossible.
    assert f"Конвенция коммитов: {COMMIT_STYLE}" in section.splitlines()
    assert "Результат задачи фиксируется:" in section
    assert f"- {ARTIFACT_POLICY[0]}" in section.splitlines()
    assert f"- {ARTIFACT_POLICY[1]}" in section.splitlines()
    assert f"- {ARTIFACT_POLICY[0]}.\n" not in section
    assert f"{COMMIT_STYLE}.\n" not in section


def test_fiksacia_only_commit_style(minimal_profile: dict) -> None:
    """Only commit_style: the section carries the commit line and no trace
    of the artifact list (no intro line, no empty stub)."""
    profile = _with_fixation(minimal_profile, commit_style=COMMIT_STYLE)
    section = _fixation_section(_render(profile, WORKFLOW_PATH))
    assert f"Конвенция коммитов: {COMMIT_STYLE}" in section.splitlines()
    assert "Результат задачи фиксируется" not in section


def test_fiksacia_only_artifact_policy(minimal_profile: dict) -> None:
    """Only artifact_policy: the section carries the list and no trace of
    the commit line."""
    profile = _with_fixation(minimal_profile, artifact_policy=ARTIFACT_POLICY)
    section = _fixation_section(_render(profile, WORKFLOW_PATH))
    assert "Результат задачи фиксируется:" in section
    assert f"- {ARTIFACT_POLICY[0]}" in section.splitlines()
    assert "Конвенция коммитов" not in section


def test_fiksacia_absent_no_trace(minimal_profile: dict) -> None:
    """Neither convention set: no section, not even the heading (T24
    optional-sections precedent)."""
    content = _render(_opted_in(minimal_profile), WORKFLOW_PATH)
    assert "Фиксация результата" not in content


def test_fiksacia_deterministic(minimal_profile: dict) -> None:
    profile = _with_fixation(
        minimal_profile,
        commit_style=COMMIT_STYLE,
        artifact_policy=ARTIFACT_POLICY,
    )
    assert _render(profile, WORKFLOW_PATH) == _render(profile, WORKFLOW_PATH)


def test_fiksacia_schema_rejects_bad_values(minimal_profile: dict) -> None:
    """Schema gate: wrong type, empty string, empty list, blank item — every
    violation rejected with the field named (jq-style path in the loader
    builds on these messages)."""
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    conventions = minimal_profile["conventions"]
    for broken in (
        {**conventions, "commit_style": ""},
        {**conventions, "commit_style": 123},
        {**conventions, "artifact_policy": []},
        {**conventions, "artifact_policy": ["ok", ""]},
        {**conventions, "artifact_policy": "не список"},
    ):
        errors = list(
            validator.iter_errors({**minimal_profile, "conventions": broken})
        )
        assert errors, f"expected rejection for {broken}"
        joined = "; ".join(
            "$." + ".".join(map(str, err.absolute_path)) for err in errors
        )
        assert "commit_style" in joined or "artifact_policy" in joined


def test_fiksacia_profile_with_both_fields_is_valid(minimal_profile: dict) -> None:
    """Both new conventions pass the schema (conventions has
    additionalProperties: false — without schema entries the profile would
    be rejected); the minimal fixture stays valid too."""
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    validator.validate(
        _with_fixation(
            minimal_profile,
            commit_style=COMMIT_STYLE,
            artifact_policy=ARTIFACT_POLICY,
        )
    )
    validator.validate(minimal_profile)


# ── Данные конвейера (T31): опциональные workflow.stages / workflow.lifecycle ─

STAGES = [
    {
        "name": "Замысел",
        "skill": "/spec",
        "artifact": "design doc",
        "skip_when": "тривиальная правка без нового поведения",
    },
    {
        "name": "Исполнение",
        "skill": "/ship",
        "artifact": "PR, review log",
        "skip_when": "-",
    },
]
LIFECYCLE = [
    "план: активный (todo/) -> архивирован (todo/archive/, merge)",
    "ошибка: intake -> при закрытии вердикт: урок -> ai/risks.md",
]


def _with_stages(minimal_profile: dict, stages=STAGES, **workflow_extra) -> dict:
    return {**_opted_in(minimal_profile), "workflow": {"stages": stages, **workflow_extra}}


def test_stages_fill_pipeline_table(minimal_profile: dict) -> None:
    """Known stages render as table rows verbatim; the explicit-skip rule
    stays under the table (methodology, not stage data)."""
    content = _render(_with_stages(minimal_profile), WORKFLOW_PATH)
    assert "| Замысел | /spec | design doc | тривиальная правка без нового поведения |" in content.splitlines()
    assert "| Исполнение | /ship | PR, review log | - |" in content.splitlines()
    assert "|  |  |  |  |" not in content  # blank scaffold rows gone
    assert "Строки этапов добавляет команда" not in content  # legend gone
    assert "Этап пропускается явно" in content  # static methodology rule
    assert "TODO" not in content


def test_lifecycle_filled_from_profile(minimal_profile: dict) -> None:
    """Lifecycle strings render as the section's list, verbatim."""
    content = _render(_with_stages(minimal_profile, lifecycle=LIFECYCLE), WORKFLOW_PATH)
    section = content.split("## Жизненный цикл артефактов", 1)[1]
    assert f"- {LIFECYCLE[0]}" in section.splitlines()
    assert f"- {LIFECYCLE[1]}" in section.splitlines()
    assert "TODO" not in section


def test_stages_without_lifecycle_drops_section(minimal_profile: dict) -> None:
    """Stages data does not leak into the lifecycle section: without
    lifecycle data the section is not rendered at all (no TODO frame)."""
    content = _render(_with_stages(minimal_profile), WORKFLOW_PATH)
    assert "## Жизненный цикл артефактов" not in content
    assert f"- {LIFECYCLE[0]}" not in content


def test_stages_optional_cells_render_dash(minimal_profile: dict) -> None:
    """A stage with only the required name renders "-" in the optional
    columns — a placeholder, not an invented value."""
    content = _render(
        _with_stages(minimal_profile, stages=[{"name": "Ретро"}]), WORKFLOW_PATH
    )
    assert "| Ретро | - | - | - |" in content.splitlines()


def test_stages_absent_keeps_empty_scaffold(minimal_profile: dict) -> None:
    """Regression: no workflow section in the profile -> byte-for-byte the
    empty frame (bare heading, no empty tables)."""
    plain = _render(_opted_in(minimal_profile), WORKFLOW_PATH)
    assert plain == _render(
        {**_opted_in(minimal_profile), "workflow": {}}, WORKFLOW_PATH
    )
    assert "|  |  |  |  |" not in plain


def test_stages_deterministic(minimal_profile: dict) -> None:
    profile = _with_stages(minimal_profile, lifecycle=LIFECYCLE)
    assert _render(profile, WORKFLOW_PATH) == _render(profile, WORKFLOW_PATH)


def test_workflow_schema_gate(minimal_profile: dict) -> None:
    """Schema gate: wrong type, empty stages, missing stage name, unknown
    key, non-string lifecycle item — every violation rejected with the
    field named."""
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    for broken in (
        {"stages": "не список"},
        {"stages": []},  # minItems 1
        {"stages": [{"skill": "/spec"}]},  # name required
        {"stages": [{"name": "Замысел", "unknown": "x"}]},  # additionalProperties
        {"stages": [{"name": ""}]},  # minLength 1
        {"stages": STAGES, "lifecycle": ["ок", ""]},  # minLength 1 on items
        {"stages": STAGES, "lifecycle": "не список"},
    ):
        errors = list(validator.iter_errors({**minimal_profile, "workflow": broken}))
        assert errors, f"expected rejection for {broken}"
        joined = "; ".join(
            "$." + ".".join(map(str, err.absolute_path)) for err in errors
        )
        assert "workflow" in joined


def test_workflow_profile_with_stages_and_lifecycle_is_valid(
    minimal_profile: dict,
) -> None:
    """stages+lifecycle pass the schema (top-level additionalProperties:
    false — without the schema section the profile would be rejected); the
    minimal fixture stays valid too."""
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    validator.validate(_with_stages(minimal_profile, lifecycle=LIFECYCLE))
    validator.validate(minimal_profile)
