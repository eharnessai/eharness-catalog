"""Golden tests for AGENTS.md Session Start (T27, Task 5 revision).

The session-start skills line renders verbatim from the profile
(``process.session_skills``) and only when the list is non-empty; the
hard-coded start-protocol skill bullet is gone (Task 5: vendor names live
in the profile, not in templates). Other process skills stay out of the
template too (controller ruling T27: plugin-specific names rot).
"""

import re
from pathlib import Path

from generators.render import (
    AGENTS_MD_PATH,
    TEMPLATE_VERSION,
    _AGENTS_MD_SECTION_TITLES,
    render_all,
)

SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"


def _session_start(minimal_profile: dict) -> str:
    """Rendered AGENTS.md text between `## Session Start` and the next `## `."""
    content = render_all(minimal_profile, {}, TEMPLATE_VERSION)[AGENTS_MD_PATH]
    section = content.split("## Session Start", 1)[1]
    return section.split("\n## ", 1)[0]


def test_session_start_golden(minimal_profile: dict) -> None:
    """Session Start renders the start skills verbatim from the profile
    (`process.session_skills`) and only when the list is non-empty: without
    it no start-protocol line renders at all (пусто → строки нет)."""
    section = _session_start(minimal_profile)
    assert "вызвать скиллы" not in section
    profile = dict(
        minimal_profile, process={"session_skills": ["my:boot", "my:plan"]}
    )
    content = render_all(profile, {}, TEMPLATE_VERSION)[AGENTS_MD_PATH]
    section = content.split("## Session Start", 1)[1].split("\n## ", 1)[0]
    assert "- При старте сессии вызвать скиллы: `my:boot`, `my:plan`." in section


def test_no_enumerated_process_skills(minimal_profile: dict) -> None:
    """Only the entry-point skill is named; other process skills stay out of
    the template (controller ruling T27: plugin-specific names rot)."""
    content = render_all(minimal_profile, {}, TEMPLATE_VERSION)[AGENTS_MD_PATH]
    assert "brainstorming" not in content
    assert "systematic-debugging" not in content


def test_render_is_deterministic(minimal_profile: dict) -> None:
    """Same profile -> byte-identical AGENTS.md (the added rule included)."""
    once = render_all(minimal_profile, {}, TEMPLATE_VERSION)[AGENTS_MD_PATH]
    again = render_all(minimal_profile, {}, TEMPLATE_VERSION)[AGENTS_MD_PATH]
    assert once == again


def test_reading_order_is_on_demand(minimal_profile):
    body = render_all(minimal_profile, {}, TEMPLATE_VERSION)["AGENTS.md"]
    assert "Порядок чтения: `ai/module-index.md` →" not in body
    assert "по необходимости" in body


# ── Preserved normalization (v0.3.0): the adopt handover list arrives raw ────


def _preserved_render(minimal_profile: dict, sections: list[dict]) -> str:
    return render_all(
        minimal_profile, {}, TEMPLATE_VERSION, extra={"preserved": sections}
    )[AGENTS_MD_PATH]


def _preserved_body(content: str) -> str:
    """Rendered text between `## Preserved` and the next `## `."""
    return content.split("## Preserved", 1)[1].split("\n## ", 1)[0]


def test_preserved_empty_section_not_rendered(minimal_profile: dict) -> None:
    """A preserved section whose content is blank renders nothing: an empty
    `### Heading` stub violates the «пусто → секция не выводится» rule."""
    content = _preserved_render(
        minimal_profile,
        [
            {"title": "Пустой", "content": "   \n\n"},
            {"title": "Содержательный", "content": "- правило раз.\n"},
        ],
    )
    assert "### Пустой" not in content
    assert "### Содержательный" in content
    assert "- правило раз." in content


def test_preserved_title_collision_gets_suffix(minimal_profile: dict) -> None:
    """A preserved title colliding with a template section heading renders
    with the ` (preserved)` suffix; a free title keeps its name."""
    content = _preserved_render(
        minimal_profile,
        [
            {"title": "Navigation", "content": "- старая ссылка.\n"},
            {"title": "Definition of Done", "content": "- старый критерий.\n"},
            {"title": "Правила работы", "content": "- правило раз.\n"},
        ],
    )
    assert "### Navigation (preserved)" in content
    assert "### Definition of Done (preserved)" in content
    lines = content.splitlines()
    assert not any(line == "### Navigation" for line in lines)
    assert not any(line == "### Definition of Done" for line in lines)
    assert "### Правила работы" in content
    assert "### Правила работы (preserved)" not in content


def test_preserved_inner_headings_demoted_below_section_level(minimal_profile:
                                                               dict) -> None:
    """Headings `#`..`###` inside preserved content drop to `####` so the
    subsection hierarchy of the Preserved section stays intact."""
    content = _preserved_render(
        minimal_profile,
        [
            {
                "title": "Правила",
                "content": "- правило раз.\n\n# Верх\n\n## Средний\n\n### Низ\n\n#### Глубокий\n",
            },
        ],
    )
    body = _preserved_body(content)
    lines = body.splitlines()
    assert "#### Верх" in lines
    assert "#### Средний" in lines
    assert "#### Низ" in lines
    # Deeper headings are untouched.
    assert "#### Глубокий" in lines
    assert not any(line in ("# Верх", "## Средний", "### Низ") for line in lines)


def test_headings_inside_code_fence_untouched(minimal_profile: dict) -> None:
    """Lines inside a fenced code block are not headings: fences of three
    backticks or three tildes keep their content verbatim."""
    content = _preserved_render(
        minimal_profile,
        [
            {
                "title": "Правила",
                "content": (
                    "```bash\n"
                    "# not a heading comment\n"
                    "## Fake Heading\n"
                    "```\n"
                    "~~~\n"
                    "### Tilde fenced heading\n"
                    "~~~\n"
                ),
            },
        ],
    )
    assert "## Fake Heading" in content
    assert "### Tilde fenced heading" in content
    assert "#### Fake Heading" not in content
    assert "#### Tilde fenced heading" not in content


def test_preserved_sections_separated_by_single_blank_line(
    minimal_profile: dict,
) -> None:
    """Exactly one blank line between rendered sections: no glued lines, no
    gaps of two or more."""
    content = _preserved_render(
        minimal_profile,
        [
            {"title": "Первая", "content": "- строка раз.\n- строка два."},
            {"title": "Вторая", "content": "- строка три.\n"},
        ],
    )
    body = _preserved_body(content)
    assert "- строка два.\n\n### Вторая" in body
    assert "- строка два.\n\n\n### Вторая" not in body
    assert "- строка два.\n### Вторая" not in body


def test_preserved_audit_survives_normalization(minimal_profile: dict) -> None:
    """The update audit still passes over the normalized render: titles read
    back without the suffix, every rule line of the old text survives."""
    from generators.preserved import lost_lines, read_preserved_sections

    old = (
        "# Старый AGENTS.md\n\n"
        "## Правила работы\n\n"
        "- правило раз.\n"
        "- правило два.\n\n"
        "### Навигация\n\n"
        "- правило три.\n"
    )
    rendered = _preserved_render(
        minimal_profile,
        [
            {
                "title": "Правила работы",
                "content": "- правило раз.\n- правило два.\n\n### Навигация\n- правило три.",
            },
            {"title": "Navigation", "content": "- старая ссылка.\n"},
            {"title": "Пустой", "content": "  \n"},
        ],
    )
    assert "### Пустой" not in rendered
    sections = read_preserved_sections(rendered)
    assert [s["title"] for s in sections] == ["Правила работы", "Navigation"]
    result = lost_lines(old, rendered)
    assert result["lost"] == [], result["lost"]


def test_template_section_titles_match_templates() -> None:
    """_AGENTS_MD_SECTION_TITLES is hand-copied from the templates; this
    test pins the copy: the level-2 headings of agents-md.j2 plus the
    quality.j2 include (lines carrying Jinja expressions ignored) are
    exactly the constant — no shadowed-section title can go stale."""
    heading_re = re.compile(r"^##\s+(.+?)\s*$")
    found: set[str] = set()
    for name in ("agents-md.j2", "quality.j2"):
        template = (SKILL_ROOT / "templates" / name).read_text(
            encoding="utf-8"
        )
        for line in template.splitlines():
            if "{{" in line or "{%" in line or "{#" in line:
                continue
            m = heading_re.match(line.strip())
            if m:
                found.add(m.group(1))
    assert found == set(_AGENTS_MD_SECTION_TITLES)


def test_preserved_title_whitespace_normalized(minimal_profile: dict) -> None:
    """A preserved title with irregular internal whitespace renders
    collapsed: the audit compares titles whitespace-insensitively, the
    rendered heading must not preserve the sloppiness."""
    content = _preserved_render(
        minimal_profile,
        [{"title": "Правила   работы", "content": "- правило раз.\n"}],
    )
    assert "### Правила работы" in content
    assert "### Правила   работы" not in content
