"""Tests for the CI enforcement pack (T15): the generated check script and
the report-only CI job snippet.

Every scenario is a real subprocess run: ``python3 -I .scaffold/check-scaffold.py``
in a tmp client repo, exactly how the client's CI would run it. The green
repo is built through the same orchestration SKILL.md prescribes
(save_profile -> render_all + render_check_script -> write_manifest).
"""

import ast
import os
import re
import shutil
import subprocess
import sys

import pytest

from conftest import ADAPTER_VERSION, client_repo
from generators.enforce import ci_job_snippet, render_check_script
from generators.manifest import read_manifest, update, write_manifest
from generators.paths import CHECK_SCRIPT_NAME
from generators.profile_loader import save_profile
from generators.render import (
    GENERATED_PURPOSE,
    ON_DEMAND_SKILLS_TARGET,
    RENDER_TARGETS,
    SKILLS_DIR,
    TEMPLATE_VERSION,
    RenderError,
    header_for,
    render_all,
)


# Commands that resolve on any dev/CI box: python3 in PATH, `make test`
# as the make-target branch (the repo helper writes a Makefile with `test:`).
DEFAULT_COMMANDS = {
    "build": "python3 --version",
    "test": "make test",
    "lint": "python3 -m py_compile svc/api/main.py",
}


def _client_repo(tmp_path, minimal_profile: dict, commands: dict | None = None):
    """A green tmp client repo: profile + render + check script, manifest
    written LAST, exactly as the init orchestration does. Returns
    (root, profile, rendered). The repo construction itself lives in the
    shared conftest helper (also used by test_harness_agents.py)."""
    profile = minimal_profile
    if commands is not None:
        profile = {**profile, "stack": {**profile["stack"], "commands": commands}}
    root, rendered = client_repo(tmp_path, profile)
    (root / "Makefile").write_text(".PHONY: test\n\ntest:\n\t@echo ok\n")
    return root, profile, rendered


def _run_check(root):
    """Run the generated script like the CI job stub does: python3 -I."""
    return subprocess.run(
        [sys.executable, "-I", str(root / CHECK_SCRIPT_NAME)],
        capture_output=True,
        text=True,
        cwd=str(root),
        timeout=120,
    )


# ── verify-пункты плана: зелёная репа и три ловли ────────────────────────────


def test_green_repo_exits_zero(tmp_path, minimal_profile: dict) -> None:
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    result = _run_check(root)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK" in result.stdout
    assert "не правлены" in result.stdout


def test_broken_nav_link_fails_naming_link(tmp_path, minimal_profile: dict) -> None:
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    agents = root / "AGENTS.md"
    agents.write_text(agents.read_text(encoding="utf-8").replace(
        "ai/build.md", "ai/no-such-file.md"
    ), encoding="utf-8")
    result = _run_check(root)
    assert result.returncode == 1
    assert "ai/no-such-file.md" in result.stdout
    assert "не существует" in result.stdout


def test_missing_command_binary_fails(tmp_path, minimal_profile: dict) -> None:
    root, profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    broken = {
        **profile,
        "stack": {
            **profile["stack"],
            "commands": {**DEFAULT_COMMANDS, "lint": "scaffold-missing-bin-xyz --flag"},
        },
    }
    save_profile(broken, str(root))
    result = _run_check(root)
    assert result.returncode == 1
    assert "scaffold-missing-bin-xyz" in result.stdout
    assert "stack.commands.lint" in result.stdout


def test_make_target_missing_fails(tmp_path, minimal_profile: dict) -> None:
    root, profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    broken = {
        **profile,
        "stack": {
            **profile["stack"],
            "commands": {**DEFAULT_COMMANDS, "test": "make no-such-target"},
        },
    }
    save_profile(broken, str(root))
    result = _run_check(root)
    assert result.returncode == 1
    assert "no-such-target" in result.stdout
    assert "не найден в Makefile" in result.stdout


def test_make_without_makefile_checks_make_binary(tmp_path, minimal_profile: dict) -> None:
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    (root / "Makefile").rename(root / "Makefile.saved")
    result = subprocess.run(
        [sys.executable, "-I", str(root / CHECK_SCRIPT_NAME)],
        capture_output=True, text=True, cwd=str(root), timeout=120,
        env={"PATH": "/scaffold-test-empty-path"},
    )
    assert result.returncode == 1
    assert "Makefile нет и бинарь make не найден в PATH" in result.stdout


def test_edited_generated_file_reported(tmp_path, minimal_profile: dict) -> None:
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    with open(root / "ai/risks.md", "a", encoding="utf-8") as f:
        f.write("\nручная правка\n")
    result = _run_check(root)
    assert result.returncode == 1
    assert "ai/risks.md" in result.stdout
    assert "правлен руками" in result.stdout


def test_deleted_generated_file_reported(tmp_path, minimal_profile: dict) -> None:
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    (root / "ai/owners.md").unlink()
    result = _run_check(root)
    assert result.returncode == 1
    assert "ai/owners.md" in result.stdout
    assert "удалён" in result.stdout


def test_folded_long_command_still_resolves(tmp_path, minimal_profile: dict) -> None:
    """safe_dump wraps plain scalars over 80 columns; the script's mini-YAML
    reader must fold the continuation back before resolving the binary."""
    long_command = "python3 --" + "very-long-flag-" + "x" * 90
    root, _profile, _rendered = _client_repo(
        tmp_path, minimal_profile, {**DEFAULT_COMMANDS, "build": long_command}
    )
    profile_text = (root / ".scaffold/scaffold.profile.yaml").read_text(encoding="utf-8")
    assert "\n    " in profile_text  # продолжение скаляра реально перенесено
    result = _run_check(root)
    assert result.returncode == 0, result.stdout + result.stderr


# ── generated-file contract: манифест, маркер, шапка, детерминизм ────────────


def test_script_recorded_in_manifest_with_template_column(tmp_path, minimal_profile: dict) -> None:
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    manifest = read_manifest(str(root))
    entries = [e for e in manifest["files"] if e["path"] == CHECK_SCRIPT_NAME]
    assert len(entries) == 1
    assert entries[0]["template"] == "check-scaffold.py.j2"
    assert entries[0]["hash"].startswith("sha256:")


def test_script_header_and_marker(tmp_path, minimal_profile: dict) -> None:
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    lines = (root / CHECK_SCRIPT_NAME).read_text(encoding="utf-8").splitlines()
    assert re.match(
        r"^# scaffold: generated v\d+\.\d+\.\d+ from check-scaffold\.py\.j2; ", lines[0]
    )
    assert lines[1].startswith("# single-source: этот файл — источник по ")
    assert "(-> " not in lines[1]  # dont_write для скрипта пуст


def test_render_check_script_is_deterministic() -> None:
    assert render_check_script(TEMPLATE_VERSION) == render_check_script(TEMPLATE_VERSION)


def test_check_script_is_stdlib_only() -> None:
    """Brief: stdlib-only, запуск python3 -I. Top-level imports must stay in
    the stdlib set; no yaml/jinja2 in the generated script."""
    tree = ast.parse(render_check_script(TEMPLATE_VERSION))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {"hashlib", "json", "re", "shlex", "shutil", "subprocess", "sys", "pathlib"}


# ── Skills section links (T28): on-demand pointers are checked too ──────────


def _client_repo_with_skills(tmp_path, minimal_profile: dict):
    """Green client repo with the skills pack: the AGENTS.md Skills section
    links .agents/skills/release/SKILL.md, the skeleton is written through
    the same init orchestration as every other target."""
    profile = {
        **minimal_profile,
        "targets": [*minimal_profile["targets"], ON_DEMAND_SKILLS_TARGET],
        "on_demand_skills": ["release"],
    }
    root = tmp_path / "client-skills"
    root.mkdir()
    save_profile(profile, str(root))
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    rendered[CHECK_SCRIPT_NAME] = render_check_script(TEMPLATE_VERSION)
    write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    (root / "Makefile").write_text(".PHONY: test\n\ntest:\n\t@echo ok\n")
    return root


SKIP_NO_GO = pytest.mark.skipif(
    shutil.which("go") is None,
    reason="тесты используют профиль с go-командами; го не в PATH",
)


@SKIP_NO_GO
def test_skills_section_link_resolves(tmp_path, minimal_profile: dict) -> None:
    """The .agents/skills/<name>/SKILL.md link in the Skills section resolves
    like a Navigation link: green repo passes the check."""
    root = _client_repo_with_skills(tmp_path, minimal_profile)
    agents = (root / "AGENTS.md").read_text(encoding="utf-8")
    assert f"`{SKILLS_DIR}/release/SKILL.md`" in agents  # link is there
    result = _run_check(root)
    assert result.returncode == 0, result.stdout + result.stderr


def test_broken_skills_section_link_fails(tmp_path, minimal_profile: dict) -> None:
    """The Skills section is scanned by the link check, not skipped: a skill
    file gone missing is reported as a dead link (не существует), not
    silently passed."""
    root = _client_repo_with_skills(tmp_path, minimal_profile)
    (root / SKILLS_DIR / "release" / "SKILL.md").unlink()
    result = _run_check(root)
    assert result.returncode == 1
    assert f"{SKILLS_DIR}/release/SKILL.md" in result.stdout
    assert "не существует" in result.stdout


@SKIP_NO_GO
def test_augment_snippet_skills_link_checked(tmp_path, minimal_profile: dict) -> None:
    """Fix round 1: in augment mode the Skills pointers live in the
    navigation snippet — the check script scans the snippet's Skills section
    too (check_nav_links covers AGENTS.md and NAV_SNIPPET), so a skill file
    gone missing fails there as well."""
    profile = {
        **minimal_profile,
        "meta": {**minimal_profile["meta"], "mode": "augment"},
        "targets": [*minimal_profile["targets"], ON_DEMAND_SKILLS_TARGET],
        "on_demand_skills": ["release"],
    }
    root = tmp_path / "client-augment"
    root.mkdir()
    (root / "AGENTS.md").write_text(
        "# hand-written AGENTS.md\n\nПравила клиента.\n", encoding="utf-8"
    )
    save_profile(profile, str(root))
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    rendered[CHECK_SCRIPT_NAME] = render_check_script(TEMPLATE_VERSION)
    write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    snippet = (root / ".scaffold/navigation-snippet.md").read_text(encoding="utf-8")
    assert "## Skills" in snippet  # pointers landed in the snippet
    result = _run_check(root)
    assert result.returncode == 0, result.stdout + result.stderr
    # Dead link in the snippet's Skills section is caught like Navigation's.
    (root / SKILLS_DIR / "release" / "SKILL.md").unlink()
    result = _run_check(root)
    assert result.returncode == 1
    assert f"{SKILLS_DIR}/release/SKILL.md" in result.stdout
    assert "не существует" in result.stdout


# ── header_for: ветка .py (T25-механизм, расширенный в T15) ──────────────────


def test_header_for_py_branch() -> None:
    header = header_for("some/script.py", purpose="проверке слоя")
    assert header == "# single-source: этот файл — источник по проверке слоя"
    multi = header_for(
        "some/script.py",
        purpose="проверке слоя",
        dont_write=(("карту модулей", "ai/module-index.md"),),
    )
    assert multi.splitlines()[1].startswith("#     сюда НЕ писать: ")


def test_header_for_check_script_via_generated_purpose() -> None:
    """The check script resolves its header through GENERATED_PURPOSE (no
    explicit purpose) — one-registration contract for the .py target."""
    assert CHECK_SCRIPT_NAME in GENERATED_PURPOSE
    header = header_for(CHECK_SCRIPT_NAME)
    assert header.startswith("# single-source: этот файл — источник по CI-проверке")
    # ...и остаётся вне Navigation: GENERATED_PURPOSE-ключ не из RENDER_TARGETS.
    assert CHECK_SCRIPT_NAME not in {path for path, _tpl in RENDER_TARGETS}


def test_header_for_still_rejects_unknown_extensions() -> None:
    with pytest.raises(RenderError, match=r"\.txt"):
        header_for("foo/bar.txt")
    with pytest.raises(RenderError, match=r"\.yaml"):
        header_for("ci/config.yaml")


# ── манифест-жизненный цикл: update перегенерирует, retire работает ──────────


def test_update_regenerates_script_when_version_changes(tmp_path, minimal_profile: dict) -> None:
    root, profile, rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    fresh = {**render_all(profile, {}, TEMPLATE_VERSION)}
    fresh[CHECK_SCRIPT_NAME] = render_check_script("9.9.9")
    report = update(str(root), fresh, profile, ADAPTER_VERSION, "9.9.9")
    assert any(a.path == CHECK_SCRIPT_NAME for a in report.updated)
    assert "from check-scaffold.py.j2" in (root / CHECK_SCRIPT_NAME).read_text(encoding="utf-8")
    assert "v9.9.9" in (root / CHECK_SCRIPT_NAME).read_text(encoding="utf-8")


def test_update_retires_script_when_absent_from_render(tmp_path, minimal_profile: dict) -> None:
    root, profile, rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    without_script = {path: c for path, c in rendered.items() if path != CHECK_SCRIPT_NAME}
    report = update(str(root), without_script, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    assert any(a.path == CHECK_SCRIPT_NAME for a in report.retired)
    manifest_paths = {
        e["path"] for e in read_manifest(str(root))["files"]
    }
    assert CHECK_SCRIPT_NAME not in manifest_paths
    assert (root / CHECK_SCRIPT_NAME).is_file()  # файл не удаляется — решение за человеком


# ── CI-сниппет: только в отчёт, в репу клиента не пишется ────────────────────


def test_ci_snippet_mentions_run_command_and_adaptation() -> None:
    snippet = ci_job_snippet()
    assert "python3 -I .scaffold/check-scaffold.py" in snippet
    assert "адаптируй" in snippet
    assert "jobs:" in snippet


def test_check_script_paths_are_canonical() -> None:
    """Brief п. 3: пути — из paths.py, не дублируются. Скрипт ссылается на
    канонические имена ровно один раз (инъекция генератором)."""
    script = render_check_script(TEMPLATE_VERSION)
    for canonical in ("scaffold.profile.yaml", "scaffold.manifest.yaml",
                      "navigation-snippet.md", "AGENTS.md"):
        assert script.count(canonical) >= 1
    assert '"Makefile"' in script  # make-ветка: корневой Makefile


# ── fix round 1 (review findings 1-5) ────────────────────────────────────────


def test_multiline_quoted_command_parses(tmp_path, minimal_profile: dict) -> None:
    """Finding 1: команду с переводом строки safe_dump пишет single-quoted
    фолдом (пустая строка = сохранённый \n); ридер обязан склеить значение
    обратно, а не вернуть покорёженный токен с ведущей кавычкой."""
    command = "echo one\necho two"
    root, _profile, _rendered = _client_repo(
        tmp_path, minimal_profile, {**DEFAULT_COMMANDS, "build": command}
    )
    profile_text = (root / ".scaffold/scaffold.profile.yaml").read_text(encoding="utf-8")
    assert "\n\n" in profile_text  # фолд с пустой строкой реально в файле
    result = _run_check(root)
    assert result.returncode == 0, result.stdout + result.stderr


def test_flow_style_commands_fail_loud(tmp_path, minimal_profile: dict) -> None:
    """Finding 2: stack.commands вне диалекта ридера (flow-style) — громкий
    FAIL с сообщением, а не тихий пропуск проверок и exit 0."""
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    profile_path = root / ".scaffold/scaffold.profile.yaml"
    out_lines = []
    in_commands = False
    for line in profile_path.read_text(encoding="utf-8").splitlines(keepends=True):
        if line.strip() == "commands:":
            in_commands = True
            out_lines.append("  commands: {build: make test, test: make test}\n")
            continue
        if in_commands:
            if line.startswith("    "):
                continue
            in_commands = False
        out_lines.append(line)
    profile_path.write_text("".join(out_lines), encoding="utf-8")
    result = _run_check(root)
    assert result.returncode == 1
    assert "вне диалекта" in result.stdout
    assert "commands:" in result.stdout


def test_flow_style_pair_line_fails_loud(tmp_path, minimal_profile: dict) -> None:
    """Finding 2, sibling case: flow-структура внутри блока (не значением
    ключа) тоже fail loud, не мусорные ключи."""
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    profile_path = root / ".scaffold/scaffold.profile.yaml"
    out_lines = []
    in_commands = False
    for line in profile_path.read_text(encoding="utf-8").splitlines(keepends=True):
        if line.strip() == "commands:":
            in_commands = True
            out_lines.append(line)
            out_lines.append("    {build: make test}\n")
            continue
        if in_commands:
            if line.startswith("    "):
                continue
            in_commands = False
        out_lines.append(line)
    profile_path.write_text("".join(out_lines), encoding="utf-8")
    result = _run_check(root)
    assert result.returncode == 1
    assert "flow-style" in result.stdout


def test_nav_links_absolute_and_dotdot_discarded(tmp_path, minimal_profile: dict) -> None:
    """Finding 3: абсолютные пути и `..` не статаются за пределами репы —
    кандидаты отбрасываются; обычная битая ссылка по-прежнему ловится."""
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    snippet = root / ".scaffold/navigation-snippet.md"
    snippet.parent.mkdir(exist_ok=True)
    snippet.write_text(
        "## Navigation\n\n"
        "- `/etc/hostname` — абсолютный путь, вне репы.\n"
        "- `../outside.md` — выход за корень.\n"
        "- `ai/really-missing.md` — а это настоящая битая ссылка.\n",
        encoding="utf-8",
    )
    result = _run_check(root)
    assert result.returncode == 1
    assert "ai/really-missing.md" in result.stdout and "не существует" in result.stdout
    assert "/etc/hostname" not in result.stdout
    assert "../outside.md" not in result.stdout


# ── T32: толерантность к рукописной навигации (augment-репы) ─────────────────


@SKIP_NO_GO
def test_augment_handwritten_navigation_prose_passes(
    tmp_path, minimal_profile: dict
) -> None:
    """A hand-written AGENTS.md (augment mode) with prose subsections under
    `## Navigation` — mid-line backtick paths, directory references and
    relative shorthands — is not a link farm: no false FAIL, exit 0."""
    profile = {
        **minimal_profile,
        "meta": {**minimal_profile["meta"], "mode": "augment"},
    }
    root = tmp_path / "client-augment"
    root.mkdir()
    (root / "AGENTS.md").write_text(
        "# hand-written AGENTS.md\n\nПравила клиента.\n"
        "\n"
        "## Navigation\n"
        "\n"
        "### Порядок чтения контекста\n"
        "\n"
        "Перед задачей прочитай по порядку: `ai/module-index.md` (карта"
        " модулей) -> `ai/build.md` (сборка) -> `ai/testing.md` (тесты).\n"
        "Кроссовые: `docs/wiki/decisions/` (ADR), `docs/wiki/todo/` (планы).\n"
        "\n"
        "### Правила экономии контекста\n"
        "\n"
        "1. **Целиком не читать:** `docs/wiki/todo/risks/`,"
        " `docs/wiki/todo/plan.md`, `docs/wiki/todo/archive/`.\n"
        "2. **Решения искать в `docs/wiki/decisions/`** по имени файла.\n"
        "\n"
        "| Что | Куда |\n"
        "|---|---|\n"
        "| Планы работ | `docs/wiki/todo/`, регистрация в `_index.md` |\n"
        "\n"
        "## Definition of Done\n"
        "\n"
        "- Тесты зелёные.\n",
        encoding="utf-8",
    )
    save_profile(profile, str(root))
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    rendered[CHECK_SCRIPT_NAME] = render_check_script(TEMPLATE_VERSION)
    write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    # augment guard: the handwritten AGENTS.md survived init untouched.
    assert "### Порядок чтения контекста" in (root / "AGENTS.md").read_text(
        encoding="utf-8"
    )
    result = _run_check(root)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "FAIL" not in result.stdout


def test_directory_nav_entry_resolves(tmp_path, minimal_profile: dict) -> None:
    """A first-token nav entry pointing at a directory (handwritten group
    maps do this) resolves via is_dir: green, not a false «файл не
    существует»."""
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    snippet = root / ".scaffold/navigation-snippet.md"
    snippet.parent.mkdir(exist_ok=True)
    snippet.write_text(
        "## Navigation\n\n"
        "- `docs/wiki/decisions/` — каталог ADR, существует как каталог.\n",
        encoding="utf-8",
    )
    (root / "docs" / "wiki" / "decisions").mkdir(parents=True)
    result = _run_check(root)
    assert result.returncode == 0, result.stdout + result.stderr


def test_broken_markdown_nav_link_fails(tmp_path, minimal_profile: dict) -> None:
    """A markdown link `[text](path)` in a nav section that resolves to
    neither file nor directory is a real dead link: exit 1, link named."""
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    snippet = root / ".scaffold/navigation-snippet.md"
    snippet.parent.mkdir(exist_ok=True)
    snippet.write_text(
        "## Navigation\n\n"
        "- [карта групп](docs/wiki/no-such-dir/_index.md) — битая ссылка.\n",
        encoding="utf-8",
    )
    result = _run_check(root)
    assert result.returncode == 1
    assert "docs/wiki/no-such-dir/_index.md" in result.stdout
    assert "не существует" in result.stdout


def test_handwritten_broken_nav_entry_still_fails(
    tmp_path, minimal_profile: dict
) -> None:
    """Tolerance is not blindness: a first-token `- `path`` entry in a
    hand-written nav section that resolves to nothing still fails — the
    generator-format link contract holds outside generated files too."""
    profile = {
        **minimal_profile,
        "meta": {**minimal_profile["meta"], "mode": "augment"},
    }
    root = tmp_path / "client-augment"
    root.mkdir()
    (root / "AGENTS.md").write_text(
        "# hand-written AGENTS.md\n\n"
        "## Navigation\n\n"
        "- `ai/really-missing.md` — ссылка в никуда.\n",
        encoding="utf-8",
    )
    save_profile(profile, str(root))
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    rendered[CHECK_SCRIPT_NAME] = render_check_script(TEMPLATE_VERSION)
    write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    result = _run_check(root)
    assert result.returncode == 1
    assert "ai/really-missing.md" in result.stdout
    assert "не существует" in result.stdout


def test_manifest_unsafe_path_rejected(tmp_path, minimal_profile: dict) -> None:
    """Finding 4: абсолютный/`..` путь в манифесте не статаются — fail loud."""
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    manifest_path = root / ".scaffold/scaffold.manifest.yaml"
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8").replace(
            "files:\n", "files:\n- path: ../evil.md\n  hash: sha256:x\n", 1
        ),
        encoding="utf-8",
    )
    result = _run_check(root)
    assert result.returncode == 1
    assert "../evil.md" in result.stdout
    assert "небезопасный путь" in result.stdout


def test_manifest_unreadable_file_reported_no_traceback(tmp_path, minimal_profile: dict) -> None:
    """Finding 5: OSError при чтении файла манифеста — человекочитаемый FAIL,
    не traceback (в истории непроваленной проверки)."""
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    victim = root / "ai/risks.md"
    victim.chmod(0o000)
    if os.access(victim, os.R_OK):  # root игнорирует chmod
        victim.chmod(0o644)
        pytest.skip("запуск под root — chmod 0 не делает файл нечитаемым")
    try:
        result = _run_check(root)
    finally:
        victim.chmod(0o644)
    assert result.returncode == 1
    assert "не читается" in result.stdout
    assert "Traceback" not in result.stderr


def test_commands_key_matched_exactly_not_by_prefix(
    tmp_path, minimal_profile: dict
) -> None:
    """A profile key whose name merely starts with "commands" (e.g.
    commands_extra) is not the commands block: the check resolves the real
    stack.commands instead of misreporting the block as off-dialect."""
    root, _profile, _rendered = _client_repo(tmp_path, minimal_profile, DEFAULT_COMMANDS)
    profile_path = root / ".scaffold" / "scaffold.profile.yaml"
    text = profile_path.read_text(encoding="utf-8")
    text = text.replace("stack:\n", "stack:\n  commands_extra: docs-only\n", 1)
    profile_path.write_text(text, encoding="utf-8")
    result = _run_check(root)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "FAIL" not in result.stdout
