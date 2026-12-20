"""Banned hard-codes (Task 5): vendor/stack tool names must not live in the
jinja2 templates of the deterministic generator. The text comes from the
profile (``process.session_skills``, ``stack.quality``,
``stack.commands.arch``, ``conventions.code_navigation``,
``conventions.docs_tooling``) and renders only when the value is non-empty;
an absent field renders no line at all — not even a heading (T24 precedent).
"""

from generators.render import TEMPLATE_VERSION, TEMPLATES_DIR, render_all

BANNED = ("superpowers", "ruff", "pytest", "docs-diataxis", "mkdocs", "gofmt")

def test_no_banned_names_in_templates():
    for tpl in TEMPLATES_DIR.rglob("*.j2"):
        text = tpl.read_text(encoding="utf-8")
        for word in BANNED:
            assert word not in text, f"{tpl}: {word}"

def test_absent_profile_fields_render_no_lines(minimal_profile):
    body = render_all(minimal_profile, {}, TEMPLATE_VERSION)["AGENTS.md"]
    assert "Первое действие в сессии" not in body
    assert "Навигация по коду" not in body
    assert "проходит (границы модулей)" not in body
    assert "Integration tests stay behind" not in body

def test_profile_values_render_verbatim(minimal_profile):
    p = dict(minimal_profile, process={"session_skills": ["my:boot"]})
    p["stack"] = {**p["stack"], "quality": ["`gofmt` applied"],
                  "commands": {**p["stack"]["commands"], "arch": "go test ./arch/..."}}
    p["conventions"] = {**p["conventions"], "code_navigation": "CodeGraph MCP: codegraph_search",
                        "docs_tooling": ["паблиш — mkdocs"]}
    r = render_all(p, {}, TEMPLATE_VERSION)
    assert "my:boot" in r["AGENTS.md"]
    assert "- `gofmt` applied" in r["AGENTS.md"]
    assert "`go test ./arch/...` проходит (границы модулей)" in r["AGENTS.md"]
    assert "CodeGraph MCP: codegraph_search" in r["AGENTS.md"]
    assert "паблиш — mkdocs" in r["docs/_index.md"]
