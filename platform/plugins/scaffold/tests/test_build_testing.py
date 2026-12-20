"""Golden tests for build/testing depth (T24): optional profile sections.

``stack.config`` (env/secrets/deploy) -> «Конфигурация» section in ai/build.md;
``testing.levels[]`` -> «Уровни и команды» table and ``testing.baseline[]`` ->
«Baseline падений» list in ai/testing.md. Optionality is the point: absent or
empty keys leave no trace in the output — not even a section heading
(context budget, slice C).
"""

from pathlib import Path

import yaml
from jsonschema import Draft7Validator

from generators.render import RENDER_TARGETS, TEMPLATE_VERSION, render_all

SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"
BUILD_PATH = "ai/build.md"
TESTING_PATH = "ai/testing.md"

# Same meaning as the schema examples, own wording: fixture strings must not
# be verbatim copies of a live client's ai/build.md.
CONFIG = {
    "env": [
        "шаблон env-файлов — .env.example; локальные значения в git не попадают",
    ],
    "secrets": [
        "секреты — только через менеджер секретов; в репе ссылки, не значения",
    ],
    "deploy": [
        "изменения окружения — коммитом в манифесты/чарты; ручные правки стенда запрещены",
    ],
}

LEVELS = [
    {
        "name": "Unit",
        "command": "go test ./...",
        "covers": "пакетные тесты",
    },
    {
        "name": "Integration",
        "command": "INTEGRATION=1 go test ./integration/",
        "env": "живой postgres",
        "covers": "RLS-политики",
    },
]

BASELINE = [
    {
        "test": "TestFlakyExport",
        "command": "go test ./...",
        "environment": "CI",
        "cause": "гонка в фикстуре",
        "workaround": "перезапуск с -count=1",
        "status": "open",
    },
    {
        "test": "TestLegacyAuth",
        "cause": "старый стенд выключен",
        "status": "wontfix",
    },
]


def _render(profile: dict, path: str) -> str:
    return render_all(profile, {}, TEMPLATE_VERSION)[path]


def test_profile_with_config_levels_baseline_is_valid(minimal_profile: dict) -> None:
    """All three optional T24 sections pass the profile schema; the minimal
    fixture (none of them) stays valid too."""
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    validator.validate(
        {
            **minimal_profile,
            "stack": {**minimal_profile["stack"], "config": CONFIG},
            "testing": {"levels": LEVELS, "baseline": BASELINE},
        }
    )
    validator.validate(minimal_profile)


def test_build_config_section_golden(minimal_profile: dict) -> None:
    """Filled stack.config renders the «Конфигурация» section with a labelled
    subsection per filled key, bullets verbatim from the profile."""
    profile = {
        **minimal_profile,
        "stack": {**minimal_profile["stack"], "config": CONFIG},
    }
    content = _render(profile, BUILD_PATH)
    assert "## Конфигурация" in content
    assert "### Env" in content and "### Секреты" in content and "### Деплой" in content
    assert f"- {CONFIG['env'][0]}" in content
    assert f"- {CONFIG['secrets'][0]}" in content
    assert f"- {CONFIG['deploy'][0]}" in content


def test_build_config_partial_renders_only_filled_subsections(
    minimal_profile: dict,
) -> None:
    """Only the filled keys get subsections; empty lists are indistinguishable
    from absent ones."""
    profile = {
        **minimal_profile,
        "stack": {
            **minimal_profile["stack"],
            "config": {"env": CONFIG["env"], "secrets": [], "deploy": []},
        },
    }
    content = _render(profile, BUILD_PATH)
    assert "## Конфигурация" in content
    assert "### Env" in content
    assert "### Секреты" not in content and "### Деплой" not in content


def test_build_without_config_no_trace(minimal_profile: dict) -> None:
    """No stack.config (or all keys empty): no «Конфигурация» heading, no
    subsection headings, no empty stub — the file ends with the regeneration
    rule as before."""
    content = _render(minimal_profile, BUILD_PATH)
    assert "Конфигурация" not in content
    profile = {
        **minimal_profile,
        "stack": {
            **minimal_profile["stack"],
            "config": {"env": [], "secrets": [], "deploy": []},
        },
    }
    assert "Конфигурация" not in _render(profile, BUILD_PATH)


def test_testing_levels_table_golden(minimal_profile: dict) -> None:
    """testing.levels[] renders the four-column table from the live testing.md
    form; omitted env/covers render as «-» (no invented environment facts)."""
    profile = {**minimal_profile, "testing": {"levels": LEVELS}}
    content = _render(profile, TESTING_PATH)
    assert "## Уровни и команды" in content
    assert "| Уровень | Команда | Окружение | Что покрывает |" in content
    assert "|---|---|---|---|" in content
    assert "| Unit | `go test ./...` | - | пакетные тесты |" in content
    assert (
        "| Integration | `INTEGRATION=1 go test ./integration/` | "
        "живой postgres | RLS-политики |" in content
    )


def test_testing_baseline_golden(minimal_profile: dict) -> None:
    """testing.baseline[] renders known-fails in the live format
    тест -> команда -> окружение -> причина -> обход -> статус, optional
    fields silently dropped."""
    profile = {**minimal_profile, "testing": {"baseline": BASELINE}}
    content = _render(profile, TESTING_PATH)
    assert "## Baseline падений" in content
    assert "не считается" in content
    assert (
        "- TestFlakyExport -> `go test ./...` -> CI -> гонка в фикстуре"
        " -> обход: перезапуск с -count=1 -> open\n"
        "- TestLegacyAuth -> старый стенд выключен -> wontfix\n" in content
    )
    # Bullets stay one per line (trim_blocks must not eat the newline after
    # the trailing inline {% endif %} of the loop body).
    assert "open- TestLegacyAuth" not in content


def test_testing_empty_no_trace(minimal_profile: dict) -> None:
    """No testing key (or empty levels/baseline): only the intro and the main
    command remain — no section headings at all."""
    content = _render(minimal_profile, TESTING_PATH)
    assert "Уровни и команды" not in content
    assert "Baseline падений" not in content
    assert f"Основная команда: `{minimal_profile['stack']['commands']['test']}`." in content
    empty = _render(
        {**minimal_profile, "testing": {"levels": [], "baseline": []}},
        TESTING_PATH,
    )
    assert "Уровни и команды" not in empty
    assert "Baseline падений" not in empty


def test_render_is_deterministic(minimal_profile: dict) -> None:
    """Same enriched profile -> byte-identical build.md and testing.md."""
    profile = {
        **minimal_profile,
        "stack": {**minimal_profile["stack"], "config": CONFIG},
        "testing": {"levels": LEVELS, "baseline": BASELINE},
    }
    for path in (BUILD_PATH, TESTING_PATH):
        assert _render(profile, path) == _render(profile, path)


def test_enriched_profile_still_renders_all_targets(minimal_profile: dict) -> None:
    """The optional-depth additions must not disturb the target set: golden
    build + testing render alongside every other static target."""
    profile = {
        **minimal_profile,
        "stack": {**minimal_profile["stack"], "config": CONFIG},
        "testing": {"levels": LEVELS, "baseline": BASELINE},
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    # review.md is conditionally rendered (empty-data gate): this profile
    # carries no process/review data, so the frame is skipped. conduct
    # (0.5.0) is opt-in: the fixture does not name the target.
    expected = (
        {path for path, _template in RENDER_TARGETS}
        | {".scaffold/README.md"}
    ) - {"ai/review.md", "ai/orchestration.md", "ai/conduct.md"}
    assert set(rendered) == expected
