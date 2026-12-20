"""Golden tests for the granularity target (T23): decomposition-pyramid
scaffold.

``ai/granularity.md`` is a frame, not content: the pyramid table ships with
empty cells, atomicity and threshold sections carry placeholders — the client's
decomposition process is filled in by a human at the interview, never invented
by the generator. Skip paths (target_skips, readiness mvp) reuse the S-4
mechanism; these tests just pin it for this target.
"""

from pathlib import Path

import yaml
from jsonschema import Draft7Validator

from generators.render import TEMPLATE_VERSION, RENDER_TARGETS, render_all, render_skips

SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"
GRANULARITY_PATH = "ai/granularity.md"


def _render(profile: dict, path: str) -> str:
    return render_all(profile, {}, TEMPLATE_VERSION)[path]


def test_scaffold_golden(minimal_profile: dict) -> None:
    """The frame renders for the minimal profile: no pyramid without levels
    (no empty table), the atomicity rule, and no TODO markers / no invented
    process facts."""
    assert GRANULARITY_PATH in {path for path, _t in RENDER_TARGETS}
    content = _render(minimal_profile, GRANULARITY_PATH)
    assert "## Пирамида декомпозиции" not in content  # no levels, no empty table
    assert "## Атомарность шага" in content
    assert "TODO" not in content
    assert "не выдумывает" not in content


def test_registered_in_all_maps(minimal_profile: dict) -> None:
    """One-registration contract: with the target in RENDER_TARGETS, the
    render picks it up together with the compact provenance header (T25 maps
    are validated by test_single_source.py); the owner pointer lives in the
    map file."""
    content = _render(minimal_profile, GRANULARITY_PATH)
    assert content.splitlines()[0].startswith("<!-- scaffold: generated v")
    assert "from granularity.j2;" in content.splitlines()[0]
    assert content.splitlines()[1].startswith(
        "<!-- single-source: править профиль"
    )
    readme = render_all(minimal_profile, {}, TEMPLATE_VERSION)[
        ".scaffold/README.md"
    ]
    assert "(-> ai/owners.md)" in readme


def test_target_skips_granularity(minimal_profile: dict) -> None:
    """target_skips: [granularity] removes the file from the render and
    records the human's reason verbatim (S-4 mechanism, pinned for the
    new target)."""
    reason = "гранулярность задач живёт в вики клиента"
    profile = {
        **minimal_profile,
        "target_skips": [{"target": "granularity", "reason": reason}],
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert GRANULARITY_PATH not in rendered
    skips = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert skips[GRANULARITY_PATH] == reason


def test_readiness_mvp_skips_granularity(minimal_profile: dict) -> None:
    """MVP readiness renders only AGENTS.md + ai/module-index.md; the
    granularity frame is not part of the minimal set."""
    profile = {**minimal_profile, "readiness": "mvp"}
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert GRANULARITY_PATH not in rendered
    skips = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert "mvp" in skips[GRANULARITY_PATH]


def test_render_is_deterministic(minimal_profile: dict) -> None:
    """Same profile -> byte-identical granularity frame."""
    assert _render(minimal_profile, GRANULARITY_PATH) == _render(
        minimal_profile, GRANULARITY_PATH
    )


# ── Данные пирамиды (T31): опциональные granularity.levels ───────────────────

LEVELS = [
    {
        "name": "L0 Initiative",
        "size": "дни–недели",
        "unit": "бизнес-намерение",
        "files": "-",
        "ac": "-",
        "gate": "-",
        "artifact": "эпик/фаза канона",
    },
    {
        "name": "L2 Engineering Task",
        "size": "≤ 2 ч",
        "unit": "1 ветка / 1 PR / 1 сессия",
        "files": "≤ ~5",
        "ac": "1–5 проверяемых",
        "gate": "peer review + человек",
        "artifact": "задачи в plan-файле",
    },
]


def _with_levels(minimal_profile: dict, levels=LEVELS) -> dict:
    return {**minimal_profile, "granularity": {"levels": levels}}


def test_levels_fill_pyramid_table(minimal_profile: dict) -> None:
    """Known levels render as table rows verbatim; the atomicity rule stays
    a prose frame; the threshold section (data-free) is not rendered."""
    content = _render(_with_levels(minimal_profile), GRANULARITY_PATH)
    assert (
        "| L2 Engineering Task | ≤ 2 ч | 1 ветка / 1 PR / 1 сессия | ≤ ~5 | "
        "1–5 проверяемых | peer review + человек | задачи в plan-файле |"
    ) in content.splitlines()
    assert "| L0 |  |  |  |  |  |  |" not in content  # blank legend rows gone
    assert "легенда-заготовка" not in content
    assert "## Атомарность шага" in content
    assert "TODO" not in content
    assert "## Пороги «слишком крупно / слишком мелко»" not in content


def test_levels_optional_cells_render_dash(minimal_profile: dict) -> None:
    """A level with only the required name renders "-" in the optional
    columns — a placeholder, not an invented value."""
    content = _render(
        _with_levels(minimal_profile, [{"name": "L1 Feature"}]), GRANULARITY_PATH
    )
    assert "| L1 Feature | - | - | - | - | - | - |" in content.splitlines()


def test_levels_absent_keeps_empty_scaffold(minimal_profile: dict) -> None:
    """Regression: no granularity section in the profile -> byte-for-byte the
    empty frame (atomicity rule, no pyramid/limits)."""
    assert _render(minimal_profile, GRANULARITY_PATH) == _render(
        {**minimal_profile, "granularity": {}}, GRANULARITY_PATH
    )
    content = _render(minimal_profile, GRANULARITY_PATH)
    assert "| L0 |" not in content
    assert "| " not in content  # no table at all


def test_levels_deterministic(minimal_profile: dict) -> None:
    assert _render(_with_levels(minimal_profile), GRANULARITY_PATH) == _render(
        _with_levels(minimal_profile), GRANULARITY_PATH
    )


def test_granularity_schema_gate(minimal_profile: dict) -> None:
    """Schema gate: wrong type, empty list, missing name, unknown key, empty
    name — every violation rejected with the field named."""
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    for broken in (
        {"levels": "не список"},
        {"levels": []},  # minItems 1
        {"levels": [{"size": "≤ 2 ч"}]},  # name required
        {"levels": [{"name": "L2", "unknown": "x"}]},  # additionalProperties
        {"levels": [{"name": ""}]},  # minLength 1
    ):
        errors = list(validator.iter_errors({**minimal_profile, "granularity": broken}))
        assert errors, f"expected rejection for {broken}"
        joined = "; ".join(
            "$." + ".".join(map(str, err.absolute_path)) for err in errors
        )
        assert "granularity" in joined


def test_granularity_profile_with_levels_is_valid(minimal_profile: dict) -> None:
    """Levels pass the schema (top-level additionalProperties: false —
    without the schema section the profile would be rejected); the minimal
    fixture stays valid too."""
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    validator.validate(_with_levels(minimal_profile))
    validator.validate(minimal_profile)
