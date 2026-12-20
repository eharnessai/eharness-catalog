"""SKILL.md (Task 13): таблица исполнителей шагов и pass-through файлов.

Дизайн 7.2: у каждого шага init/update назван исполнитель; сниппеты скана
и инвентаризации не печатают полный результат в контекст — пишут в
`.scaffold/tmp/` и печатают только сводку. Тесты читают файл скилла
дословно: это инструкции, не код.
"""

import conftest

SKILL_ROOT = conftest.SKILL_ROOT


def test_executor_table_lists_every_step():
    text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "## Исполнители шагов" in text
    table = text.split("## Исполнители шагов", 1)[1].split("\n## ", 1)[0]
    rows = [l for l in table.splitlines() if l.startswith("|") and "---" not in l and not l.startswith("| Шаг")]
    assert len(rows) >= 4
    for row in rows:
        assert row.rsplit("|", 2)[-2].strip().startswith(("ведущий", "сабагент")), row
    joined = " ".join(rows).lower()
    for kw in ("интервью", "скан репы", "профиля", "генерация"):
        assert kw in joined, kw


def test_skill_md_passes_results_through_files():
    text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "discover_to_file" in text
    assert "print(discover(" not in text and "print(scan_repo(" not in text


def test_skill_md_covers_new_interview_and_report():
    text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    for needle in ("lead-only", "harnesses", "harness_enforcement", "harness_report",
                   "harness_warnings", "code_navigation", "machine_deny"):
        assert needle in text, needle
