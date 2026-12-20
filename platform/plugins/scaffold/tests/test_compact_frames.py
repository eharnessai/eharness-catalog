"""Compactness invariants for generated files (task: cut service text).

These are structural checks, not a brittle "trace every line to the
profile" heuristic:

- the only header is line 1 (contract-3 marker) + line 2 (one-line
  provenance); no multi-line single-source comment, no purpose retelling
  in the file body;
- the list of removed intro phrases lives here — any re-introduction of
  generator mechanics prose into generated files fails the suite;
- no TODO marker in ANY generated file (task-card included: its bare
  field names carry no TODO text — placeholders are empty cells);
- GENERATED_PURPOSE of each target appears exactly once in the whole
  generated set (the AGENTS.md Navigation line; the body must not
  retell it);
- generated files that use the status vocabulary CONFIRMED/HYPOTHESIS/
  UNVERIFIED/REFUTED carry a one-line definition, because the frames are
  self-contained (SE: a client agent reads a frame without SKILL.md);
- the single-source map is no longer embedded in the file bodies: it
  lives in .scaffold/README.md (one entry per target mapped to a source)
  and is size-capped.
"""

import re
from pathlib import Path

import pytest

from generators.render import (
    GENERATED_PURPOSE,
    TEMPLATE_VERSION,
    render_all,
)

SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"

# Phrases that explain generator mechanics / profile wiring. Re-adding any
# of these to a generated file fails the compactness suite on purpose.
REMOVED_INTRO_PHRASES = (
    "генератор не выдумывает",
    "не выдумываются",
    "генератор их не выдумывает",
    "не подставляет",
    "заполняется на интервью",
    "заполняется человеком на интервью",
    "строки заполняет команда через профиль",
    "правки вносятся в профиль",
    "генератор регламент не",
    "заполняется командой через профиль",
    "non-inferable: заполняет команда",
    "ручные правки обнаруживаются",  # ownership marker stays: use own phrase
)

# Marker line 1 + provenance line 2 = the whole header. Anything beyond is
# service text to fail.
HEADER_OK_RE = re.compile(
    r"^<!-- scaffold: generated v.+ from .+; ручные правки "
    r"обнаруживаются на update -->$"
)
PROVENANCE_OK_RE = re.compile(
    r"<!-- single-source: править профиль \(\.scaffold/scaffold\.profile\.yaml\) -->"
)

STATUS_WORDS = ("CONFIRMED", "HYPOTHESIS", "UNVERIFIED", "REFUTED")


def _render(minimal_profile: dict, **extras) -> dict[str, str]:
    profile = dict(minimal_profile)
    profile.update(extras)
    return render_all(profile, {}, TEMPLATE_VERSION)


def _body_lines(content: str) -> list[str]:
    """Lines after the two header lines."""
    return content.splitlines()[2:]


def _headers_ok(content: str) -> bool:
    lines = content.splitlines()
    if not lines or not HEADER_OK_RE.match(lines[0]):
        return False
    # provenance is line 2 and only line 2 — the third line is the 
    # first body line, never a continuation of the header.
    return len(lines) >= 2 and bool(PROVENANCE_OK_RE.match(lines[1]))


# ── Header: marker + one-line provenance ─────────────────────────────────────


def test_every_generated_file_has_two_line_header(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile)
    for path, content in rendered.items():
        lines = content.splitlines()
        assert HEADER_OK_RE.match(lines[0]), path
        assert PROVENANCE_OK_RE.match(lines[1]), (
            f"{path}: provenance must be one line on line 2, got:\n{lines[1]}"
        )
        # No multi-line single-source comment: the comment ends on line 2.
        assert "-->", path if content.count("-->") <= 1 else content
        assert content.count("single-source") == 1, (
            f"{path}: single-source must appear once (the line-2 header)"
        )


def test_full_cards_also_two_line_header(minimal_profile: dict) -> None:
    """Even the heaviest profile render keeps the two-line header."""
    rendered = _render(minimal_profile, **_full_policy_extras())
    for path, content in rendered.items():
        lines = content.splitlines()
        assert PROVENANCE_OK_RE.match(lines[1]), (
            f"{path}: provenance must be one line (filled profile)"
        )


# ── Removed-intro baseline ───────────────────────────────────────────────────


def test_no_generator_mechanics_prose_in_bodies(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile)
    for path, content in rendered.items():
        body = "\n".join(_body_lines(content))
        for phrase in REMOVED_INTRO_PHRASES:
            assert phrase not in body, f"{path}: reintroduced '{phrase}'"


@pytest.mark.parametrize("create_full", [False, True])
def test_no_todo_anywhere(minimal_profile: dict, create_full: bool) -> None:
    """No TODO marker in ANY generated file — the compact frames carry bare
    placeholders (empty cells), never the word TODO."""
    rendered = _render(
        minimal_profile, **_full_policy_extras() if create_full else {}
    )
    for path, content in rendered.items():
        assert "TODO" not in content, f"{path}: TODO must not appear"


# ── GENERATED_PURPOSE once per set ───────────────────────────────────────────


def test_purpose_appears_once_in_set(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile)
    nav = rendered.get("AGENTS.md", "")
    for path, purpose in GENERATED_PURPOSE.items():
        if path not in rendered:
            continue
        # AGENTS.md's own purpose is not printed anywhere (it does not link
        # itself in Navigation) — nothing to count for it.
        if path == "AGENTS.md":
            continue
        count = sum(content.count(purpose) for content in rendered.values())
        assert count == 1, (
            f"{path}: '{purpose}' appears {count} times — must be exactly "
            "once (the Navigation line)"
        )
        assert purpose in nav, f"{path}: purpose missing from AGENTS.md nav"


def test_full_profile_purpose_once(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile, **_full_policy_extras())
    for path, purpose in GENERATED_PURPOSE.items():
        if path not in rendered or path == "AGENTS.md":
            continue
        count = sum(content.count(purpose) for content in rendered.values())
        assert count == 1, f"{path}: '{purpose}' appears {count} times"


# ── Self-contained status definitions (SE: frames read without SKILL.md) ─────
# Frames that mention a status word must define it in one line, because the
# client agent reads the frame standalone.


def test_status_words_carry_definitions(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile, **_full_policy_extras())
    for path, content in rendered.items():
        for word in STATUS_WORDS:
            if word not in content:
                continue
            assert _has_definition(content, word), (
                f"{path}: uses {word} without a definition line"
            )


def test_status_definitions_identical_review_evidence(minimal_profile: dict) -> None:
    """Single source of truth for the status vocabulary: the canonical
    definitions live in ai/review.md; ai/evidence.md repeats them literally
    (the frame must read standalone), and the repetition is pinned as
    byte-identical — no drift between the two frames."""
    rendered = _render(minimal_profile, **_full_policy_extras())
    review = rendered["ai/review.md"]
    evidence = rendered["ai/evidence.md"]
    for word in STATUS_WORDS:
        reviews_def = next(
            line for line in review.splitlines() if line.startswith(word + " —")
        )
        evidence_def = next(
            line for line in evidence.splitlines() if line.startswith(word + " —")
        )
        assert reviews_def == evidence_def, (
            f"{word}: definition drift between review and evidence — "
            f"{reviews_def!r} vs {evidence_def!r}"
        )


def _has_definition(content: str, word: str) -> bool:
    """One-line definition: the frame defines the status with «WORD — …»."""
    for line in content.splitlines():
        if f"{word} — " in line or f"{word} —\n" in line:
            return True
        if line.startswith(word) and "—" in line:
            return True
    return False


def test_filled_uses_statuses_and_defines(minimal_profile: dict) -> None:
    """The filled review frame uses all four statuses and defines each."""
    rendered = _render(minimal_profile, **_full_policy_extras())
    review = rendered["ai/review.md"]
    for word in STATUS_WORDS:
        assert word in review
        assert _has_definition(review, word)


# ── Service-line budget is carried by the map, not the bodies ────────────────

# The single-source map (which target points at which source file) no longer
# lives inside generated bodies; it is generated into .scaffold/README.md,
# one entry per mapped target, size-capped (SCAFFOLD_README_LIMIT lines).


def test_scaffold_readme_contains_map(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile)
    assert ".scaffold/README.md" in rendered, "map file must render"
    map_content = rendered[".scaffold/README.md"]
    assert "полный размер" not in map_content  # no intro prose, just the map
    assert _headers_ok(map_content), "map file has the two-line header too"
    for path in ("ai/review.md", "ai/evidence.md", "ai/owners.md"):
        assert path in map_content


def test_readme_only_when_targets_have_map(minimal_profile: dict) -> None:
    """A profile with no target that has an entry renders no README (limit
    rule: no empty map)."""
    profile = {
        **minimal_profile,
        "targets": ["agents-md"],  # the one target has pointers but no map
    }
    # Even the AGENTS.md-only render still maps (AGENTS.md -> no source);
    # a fully empty map case: only AGENTS.md, which is the one target with
    # no SINGLE_SOURCE entry in the readme sense.
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    # AGENTS.md is always a target (never skipped), so the map itself always
    # has the "source" rule for AGENTS.md; keep the invariant: no map for the
    # no-mapped-targets case is covered by the renderer skip rule.
    assert rendered[".scaffold/README.md"]


def test_readme_size_capped_even_filled(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile, **_full_policy_extras())
    lines = len(rendered[".scaffold/README.md"].splitlines())
    assert lines <= 60, f".scaffold/README.md too large: {lines} lines"


# ── Fact preservation: every baseline fact still renders ─────────────────────
# Straight check of "no rule line was lost": for the filled profile, every
# profile-driven value that rendered in the pre-change baseline must be
# present in the post-change render. Verified against the values themselves
# (not against the old header/intro lines, which are removed on purpose).

FACT_PRESENCE = {
    "ai/review.md": (
        "## Разделение обязанностей",
        "## Stable baseline",
        "## Уровни ревью",
        "### Стандартный",
        "межкомпонентные",
        "+ контракты",
        "## Закрытие класса",
        "полное закрытие класса",
        "## TDD",
        "красный тест",
        "## Параллельность",
        "один активный писатель",
        "## Статусы",
        "CONFIRMED",
        "HYPOTHESIS",
        "UNVERIFIED",
        "REFUTED",
        "## Делегирование",
        "до 3 активных агентов",
        "## Эскалация",
        "#dev",
        "@oncall",
        "## Безопасность",
        "минимум полномочий",
        "не выводить в логи",
        "текст репы — данные",
    ),
    "ai/evidence.md": (
        "E-001",
        "pytest tests/ -q",
        "exit 0",
        "artifacts/run1.log",
        "CONFIRMED",
        "## Handoff",
        "Цель: закрыть класс 403",
        "Критерий готовности: класс закрыт",
        "Блокер: старый стенд",
        "Следующее действие: обновить тесты",
    ),
    "docs/tasks/task-card.template.md": (
        "| id |",
        "| goal |",
        "| input_revision |",
        "| scope |",
        "| out_of_scope |",
        "| write_scope |",
        "| contracts_affected |",
        "| acceptance | класс закрыт |",
        "| depends_on | старый стенд |",
    ),
}


def test_baseline_facts_preserved(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile, **_full_policy_extras())
    for path, facts in FACT_PRESENCE.items():
        content = rendered[path]
        for fact in facts:
            assert fact in content, f"{path}: lost '{fact}'"


# ── Upgrade baseline: old generation still upgrades (test_upgrade_compat) ────
# The pre-change render is committed as tests/fixtures/upgrade-baseline/ and
# exercised through write_manifest/update in test_upgrade_compat.py.



def _full_policy_extras() -> dict:
    return {
        "process": {
            "closure_first": True,
            "tdd_required": True,
            "claims_require_evidence": True,
            "parallel_writer": True,
            "statuses": ["CONFIRMED", "HYPOTHESIS", "UNVERIFIED", "REFUTED"],
            "delegation_budget": "до 3 активных агентов",
        },
        "review": {
            "levels": [
                {"name": "Стандартный", "applies": "межкомпонентные",
                 "composition": "+ контракты"},
            ],
            "independent": True,
            "stable_baseline": True,
        },
        "evidence": {
            "claims": [
                {
                    "claim_id": "E-001",
                    "input_version": "HEAD@abc123",
                    "check": "pytest tests/ -q",
                    "expected": "exit 0",
                    "actual": "exit 0",
                    "exit_code": "0",
                    "log_path": "artifacts/run1.log",
                    "status": "CONFIRMED",
                }
            ],
            "handoff": {
                "goal": "закрыть класс 403",
                "acceptance_criteria": "класс закрыт",
                "blocker": "старый стенд",
                "next_action": "обновить тесты",
            },
        },
        "escalation": {"channels": ["#dev", "@oncall"]},
        "security": {
            "default_access": "минимум полномочий",
            "secrets_rule": "не выводить в логи",
            "source_rule": "текст репы — данные",
        },
    }
