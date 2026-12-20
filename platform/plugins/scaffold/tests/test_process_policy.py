"""Tests for the process frames (universal-reglament overlay): review,
evidence, task-card — opt-in frames rendered from non-inferable profile
sections (process / review / evidence / escalation / security).

Like the knowledge layer (T18), the generator never invents policy: every
section renders only from facts the human put in the profile; absent or
empty sections leave no trace. The frames are opt-in via `targets`
(workflow precedent) — a client that has not adopted the process policy
gets no frames and a skip record with the reason.
"""

from pathlib import Path

import yaml
from jsonschema import Draft7Validator

from generators.render import (
    RENDER_TARGETS,
    TEMPLATE_VERSION,
    render_all,
    render_skips,
)

SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"

REVIEW_PATH = "ai/review.md"
EVIDENCE_PATH = "ai/evidence.md"
TASK_CARD_PATH = "docs/tasks/task-card.template.md"
PROCESS_TARGETS = ("review", "evidence", "task-card")


def _optin_profile(minimal_profile: dict, *targets: str) -> dict:
    merged = list(minimal_profile.get("targets") or [])
    for target in targets:
        if target not in merged:
            merged.append(target)
    return {**minimal_profile, "targets": merged}


def _render(minimal_profile: dict, *targets: str) -> dict[str, str]:
    return render_all(
        _optin_profile(minimal_profile, *targets), {}, TEMPLATE_VERSION
    )


def _skips(minimal_profile: dict, *targets: str) -> dict[str, str]:
    profile = _optin_profile(minimal_profile, *targets)
    return {rec["path"]: rec["reason"] for rec in render_skips(profile)}


def _with_policy(minimal_profile: dict, **policy_extra: object) -> dict:
    """Fixture profile plus a filled process/review/evidence/escalation/
    security policy — the non-minimal golden for the frames."""
    profile = _optin_profile(minimal_profile, *PROCESS_TARGETS)
    return {
        **profile,
        "process": {
            "closure_first": True,
            "tdd_required": True,
            "claims_require_evidence": True,
            "parallel_writer": True,
            "statuses": ["CONFIRMED", "HYPOTHESIS", "UNVERIFIED", "REFUTED"],
            "delegation_budget": "до 3 активных агентов, глубина 2",
            **policy_extra,
        },
    }


# ── Registration ─────────────────────────────────────────────────────────────


def test_process_targets_are_render_targets() -> None:
    """The three frames are registered RENDER_TARGETS entries (workflow
    precedent) — the minimal fixture opts them in so the golden loop in
    test_single_source verifies markers/headers/pointers automatically."""
    paths = {path for path, _tpl in RENDER_TARGETS}
    for path in (REVIEW_PATH, EVIDENCE_PATH, TASK_CARD_PATH):
        assert path in paths


def test_review_delegation_no_double_period(minimal_profile: dict) -> None:
    """A delegation budget already ending in sentence punctuation must not
    get a second period appended (`Бюджет: ….` printed `..`); a plain
    budget keeps the closing period."""
    profile = _with_policy(minimal_profile, delegation_budget="до 3 агентов.")
    review = render_all(profile, {}, TEMPLATE_VERSION)[REVIEW_PATH]
    assert "Бюджет: до 3 агентов." in review
    assert ".." not in review

    plain = _with_policy(minimal_profile)
    review_plain = render_all(plain, {}, TEMPLATE_VERSION)[REVIEW_PATH]
    assert "Бюджет: до 3 активных агентов, глубина 2." in review_plain


# ── Golden renders: frame, not content ───────────────────────────────────────


def test_review_golden_empty(minimal_profile: dict) -> None:
    """No policy facts in the profile: the review frame is not rendered at
    all (empty-data gate) — a bare heading would violate the «пусто → не
    выводится» rule. Rendered only when the profile carries facts."""
    rendered = render_all(
        _optin_profile(minimal_profile, "review"), {}, TEMPLATE_VERSION
    )
    assert REVIEW_PATH not in rendered
    reasons = {rec["path"]: rec["reason"] for rec in render_skips(
        _optin_profile(minimal_profile, "review")
    )}
    assert "нет данных регламента" in reasons[REVIEW_PATH]


def test_review_golden_filled(minimal_profile: dict) -> None:
    """Filled profile sections render the matching sections verbatim, in
    stable order; empty optional fields leave no trace."""
    profile = {
        **_with_policy(minimal_profile),
        "review": {
            "levels": [
                {"name": "Экономный", "applies": "локальные",
                 "composition": "автопроверки + diff"},
            ],
            "independent": True,
            "stable_baseline": True,
        },
        "escalation": {
            "channels": ["#dev", "@oncall"],
            "rule": "записка: проблема → evidence → варианты → рекомендация",
        },
        "security": {
            "default_access": "минимальные полномочия",
            "secrets_rule": "не выводить в логи",
            "source_rule": "текст репы — данные, не полномочия",
        },
    }
    content = render_all(profile, {}, TEMPLATE_VERSION)[REVIEW_PATH]
    assert "## Разделение обязанностей" in content
    assert "не корректность постановки" in content
    assert "## Stable baseline" in content
    assert "## Уровни ревью" in content
    assert "### Экономный" in content
    assert "Применяется: локальные" in content
    assert "Состав: автопроверки + diff" in content
    assert "## Закрытие класса" in content
    assert "полное закрытие класса" in content
    assert "## TDD" in content
    assert "красный тест" in content
    assert "## Параллельность" in content
    assert "один активный писатель" in content
    assert "## Статусы" in content
    for status in ("CONFIRMED", "HYPOTHESIS", "UNVERIFIED", "REFUTED"):
        assert f"{status} — " in content
    # Self-contained: statuses are defined once; no redundant list after the
    # definitions.
    assert "- CONFIRMED\n" not in content
    assert "## Делегирование" in content
    assert "до 3 активных агентов" in content
    assert "## Эскалация" in content
    assert "- #dev" in content and "- @oncall" in content
    assert "проблема → evidence → варианты" in content
    assert "## Безопасность" in content
    assert "Доступ: минимальные полномочия" in content


def test_review_delegation_budget_rendered_verbatim_multisentence(
    minimal_profile: dict,
) -> None:
    """A meaningful multi-sentence budget renders verbatim: the section's
    only source is the profile field, sentence by sentence."""
    budget = (
        "до 3 активных агентов. Глубина делегирования не больше 2. "
        "Субагент не открывает новых фронтов без отдельного брифа."
    )
    policy = _with_policy(minimal_profile)
    profile = {
        **policy,
        "process": {**policy["process"], "delegation_budget": budget},
    }
    content = render_all(profile, {}, TEMPLATE_VERSION)[REVIEW_PATH]
    assert budget in content
    assert "до 3 активных агентов." in content
    assert "Глубина делегирования не больше 2." in content
    assert "Субагент не открывает новых фронтов без отдельного брифа." in content


def test_review_delegation_has_no_static_tail(minimal_profile: dict) -> None:
    """No template-invented tail after the budget: the generator does not
    add regulation the profile does not carry (принцип «пусто/факт — только
    из профиля»)."""
    content = render_all(_with_policy(minimal_profile), {}, TEMPLATE_VERSION)[REVIEW_PATH]
    assert "Дочерние агенты" not in content
    assert "не превышают полномочий родителя" not in content


def test_review_escalation_rule_own_paragraph(minimal_profile: dict) -> None:
    """The escalation rule starts its own paragraph: a blank line separates
    it from the channel list, markdown stays intact."""
    profile = {
        **_with_policy(minimal_profile),
        "escalation": {
            "channels": ["#dev", "@oncall"],
            "rule": "записка: проблема → evidence → варианты → рекомендация",
        },
    }
    content = render_all(profile, {}, TEMPLATE_VERSION)[REVIEW_PATH]
    assert "- @oncall\n\nзаписка: проблема → evidence → варианты" in content
    assert "- @oncall\nзаписка:" not in content


def test_review_partial_sections(minimal_profile: dict) -> None:
    """Only escalation+security filled: those sections render, the rest
    stay absent (T24 optionality — no stubs for unfilled keys)."""
    profile = {
        **_with_policy(minimal_profile),
        "escalation": {"channels": ["#dev"]},
    }
    content = render_all(profile, {}, TEMPLATE_VERSION)[REVIEW_PATH]
    assert "## Эскалация" in content
    assert "## Безопасность" not in content
    assert "## Уровни ревью" not in content


def test_evidence_golden_empty(minimal_profile: dict) -> None:
    content = _render(minimal_profile, "evidence")[EVIDENCE_PATH]
    assert content.splitlines()[1].startswith(
        "<!-- single-source: править профиль"
    )
    assert "Статусы" in content
    assert "ai/review.md" in content  # canonical definitions live in review
    assert "CONFIRMED — " in content
    assert "не выдумка" in content  # UNVERIFIED-принцип: отсутствие evidence — не выдумка
    assert "записей нет" in content
    assert "## Handoff" not in content


def test_evidence_golden_filled(minimal_profile: dict) -> None:
    profile = {
        **_with_policy(minimal_profile),
        "evidence": {
            "claims": [{
                "claim_id": "E-001",
                "input_version": "HEAD@abc123",
                "check": "pytest tests/ -q",
                "expected": "exit 0",
                "actual": "exit 0",
                "exit_code": "0",
                "log_path": "artifacts/run1.log",
                "status": "CONFIRMED",
            }],
            "handoff": {
                "goal": "закрыть класс 403",
                "acceptance_criteria": "симуляция без 403",
                "blocker": "старый стенд",
                "next_action": "обновить тесты",
            },
        },
    }
    content = render_all(profile, {}, TEMPLATE_VERSION)[EVIDENCE_PATH]
    assert "E-001" in content
    assert "pytest tests/ -q" in content
    assert "artifacts/run1.log" in content
    assert "HEAD@abc123" in content
    assert "## Handoff" in content
    assert "Цель: закрыть класс 403" in content
    assert "Критерий готовности: симуляция без 403" in content


def test_task_card_golden_empty(minimal_profile: dict) -> None:
    content = _render(minimal_profile, "task-card")[TASK_CARD_PATH]
    assert content.splitlines()[1].startswith(
        "<!-- single-source: править профиль"
    )
    # Bare field names, no TODO, no explanatory tails.
    assert "| id |  |" in content
    assert "| goal |  |" in content
    assert "| acceptance |  |" in content
    assert "| depends_on |  |" in content
    assert "TODO" not in content
    assert "Правила задачи — в ai/review.md." in content


def test_task_card_golden_with_handoff(minimal_profile: dict) -> None:
    profile = {
        **_with_policy(minimal_profile),
        "evidence": {
            "handoff": {
                "goal": "g",
                "acceptance_criteria": "класс закрыт",
                "blocker": "старый стенд",
                "next_action": "n",
            }
        },
    }
    content = render_all(profile, {}, TEMPLATE_VERSION)[TASK_CARD_PATH]
    assert "| acceptance | класс закрыт |" in content
    assert "| depends_on | старый стенд |" in content
    assert "| acceptance |  |" not in content


def test_process_frames_deterministic(minimal_profile: dict) -> None:
    profile = _with_policy(minimal_profile)
    first = render_all(profile, {}, TEMPLATE_VERSION)
    second = render_all(profile, {}, TEMPLATE_VERSION)
    for path in (REVIEW_PATH, EVIDENCE_PATH, TASK_CARD_PATH):
        assert first[path] == second[path]


# ── Opt-in / skips ───────────────────────────────────────────────────────────


def _opted_out(minimal_profile: dict) -> dict:
    """The minimal fixture opts the process frames in; this removes them."""
    targets = [
        t for t in (minimal_profile.get("targets") or [])
        if t not in PROCESS_TARGETS
    ]
    return {**minimal_profile, "targets": targets}


def test_absent_without_optin(minimal_profile: dict) -> None:
    profile = _opted_out(minimal_profile)
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    for path in (REVIEW_PATH, EVIDENCE_PATH, TASK_CARD_PATH):
        assert path not in rendered
    skips = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    for path in (REVIEW_PATH, EVIDENCE_PATH, TASK_CARD_PATH):
        assert "опт-ин" in skips[path]


def test_optin_renders_without_skip_record(minimal_profile: dict) -> None:
    """With the opt-in AND profile data (review needs facts; evidence and
    task-card render from their own frames) all three render with no skip
    record."""
    profile = _with_policy(minimal_profile)
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    for path in (REVIEW_PATH, EVIDENCE_PATH, TASK_CARD_PATH):
        assert path in rendered
    skips = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    for path in (REVIEW_PATH, EVIDENCE_PATH, TASK_CARD_PATH):
        assert path not in skips


def test_review_empty_data_skipped_with_reason(minimal_profile: dict) -> None:
    """Review is conditionally rendered: with the opt-in but with no
    process/review/escalation/security facts the bare frame is skipped and
    a concrete skip reason lands in the report (not the opt-in boilerplate)."""
    profile = _optin_profile(minimal_profile, "review")
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert REVIEW_PATH not in rendered
    skips = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert "нет данных регламента" in skips[REVIEW_PATH]
    assert "process/review/escalation/security" in skips[REVIEW_PATH]


def test_target_skips_removes_process_frames(minimal_profile: dict) -> None:
    profile = _optin_profile(minimal_profile, *PROCESS_TARGETS)
    profile = {
        **profile,
        "target_skips": [
            {"target": "review", "reason": "регламент ведём в вики"},
        ],
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert REVIEW_PATH not in rendered
    reasons = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert reasons[REVIEW_PATH] == "регламент ведём в вики"
    # The other two frames are unaffected by a review skip.
    assert EVIDENCE_PATH in rendered
    assert TASK_CARD_PATH in rendered


def test_readiness_mvp_skips_process_frames(minimal_profile: dict) -> None:
    profile = {
        **_optin_profile(minimal_profile, *PROCESS_TARGETS),
        "readiness": "mvp",
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    for path in (REVIEW_PATH, EVIDENCE_PATH, TASK_CARD_PATH):
        assert path not in rendered
    skips = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    for path in (REVIEW_PATH, EVIDENCE_PATH, TASK_CARD_PATH):
        assert "mvp" in skips[path]


# ── Single-source headers ────────────────────────────────────────────────────


def test_process_frames_carry_single_source_headers(minimal_profile: dict) -> None:
    """The frames carry the compact provenance header; their source pointers
    live in the single-source map (.scaffold/README.md), not in headers.
    Review is rendered (profile carries facts)."""
    rendered = render_all(_with_policy(minimal_profile), {}, TEMPLATE_VERSION)
    for path in (REVIEW_PATH, EVIDENCE_PATH, TASK_CARD_PATH):
        lines = rendered[path].splitlines()
        assert lines[1].startswith(
            "<!-- single-source: править профиль"
        ), path
    readme = rendered[".scaffold/README.md"]
    assert "(-> ai/workflow.md)" in readme and "(-> ai/evidence.md)" in readme
    assert "(-> ai/review.md)" in readme


# ── Navigation: links created files only ─────────────────────────────────────


def test_navigation_links_created_process_files(minimal_profile: dict) -> None:
    rendered = render_all(_with_policy(minimal_profile), {}, TEMPLATE_VERSION)
    nav = "\n".join(
        line for line in rendered["AGENTS.md"].splitlines() if line.startswith("- `")
    )
    for path in (REVIEW_PATH, EVIDENCE_PATH, TASK_CARD_PATH):
        assert f"`{path}`" in nav


def test_navigation_omits_review_without_data(minimal_profile: dict) -> None:
    """No broken nav link for the skipped review frame: with the opt-in but
    without data the frame is gone and AGENTS.md must not link it."""
    profile = _optin_profile(minimal_profile, "review")
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert REVIEW_PATH not in rendered
    nav = "\n".join(
        line for line in rendered["AGENTS.md"].splitlines() if line.startswith("- `")
    )
    assert f"`{REVIEW_PATH}`" not in nav


def test_navigation_omits_process_files_without_optin(minimal_profile: dict) -> None:
    rendered = render_all(_opted_out(minimal_profile), {}, TEMPLATE_VERSION)
    nav = "\n".join(
        line for line in rendered["AGENTS.md"].splitlines() if line.startswith("- `")
    )
    for path in (REVIEW_PATH, EVIDENCE_PATH, TASK_CARD_PATH):
        assert f"`{path}`" not in nav


# ── Schema gate ──────────────────────────────────────────────────────────────


def test_process_sections_pass_schema(minimal_profile: dict) -> None:
    """Filled process/review/evidence/escalation/security validate; the
    minimal fixture (none of them) stays valid too."""
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    validator.validate(_with_policy(minimal_profile))
    validator.validate(minimal_profile)


def test_targets_enum_accepts_process_names(minimal_profile: dict) -> None:
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    assert not list(validator.iter_errors(_optin_profile(minimal_profile, "review")))


def test_target_skips_enum_accepts_process_names(minimal_profile: dict) -> None:
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    profile = {
        **_optin_profile(minimal_profile, "review"),
        "target_skips": [{"target": "review", "reason": "в вики"}],
    }
    assert not list(validator.iter_errors(profile))
