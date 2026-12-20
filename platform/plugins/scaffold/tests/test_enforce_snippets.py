"""CI-проверка сниппетов (Task 13): ``check_snippets`` в сгенерированном
скрипте ``.scaffold/check-scaffold.py``.

Каждый сценарий — реальный запуск ``python3 -I .scaffold/check-scaffold.py``
в tmp-репе клиента, как это сделал бы CI. Репа строится той же
init-оркестрацией, что в T/test_enforce.py (``conftest.client_repo``):
профиль с machine_deny-зоной, рендер + свежий скрипт, манифест последним.
Обязательность задаётся ``harness_enforcement`` профиля; остальные
фрагменты сниппета необязательные — предупреждение, exit code не меняют.
Реальный HOME не трогается: без ``--local`` скрипт пользовательские конфиги
(DSH-профиль) не читает вовсе (см. test_user_config_checked_only_locally).
"""

import json
import os
import subprocess
import sys

from conftest import (
    _fenced_json,
    _minimal_profile_dict,
    _with_machine_deny,
    client_repo,
)

# Команды, резолвящиеся на любой машине (как в test_enforce): скрипт
# проверяет резолвимость stack.commands, и она не должна зависеть от go.
DEFAULT_COMMANDS = {
    "build": "python3 --version",
    "test": "make test",
    "lint": "python3 -m py_compile svc/api/main.py",
}


def _run(root, *args, home=None):
    """Запуск скрипта; `home` подменяет HOME только в env подпроцесса —
    для сценариев --local с пользовательским профилем DSH (реальный HOME
    не читается и не пишется ни одним тестом)."""
    env = None if home is None else {**os.environ, "HOME": str(home)}
    return subprocess.run([sys.executable, "-I", ".scaffold/check-scaffold.py", *args],
                          cwd=root, capture_output=True, text=True, env=env)


def _repo_with_snippet(tmp_path, enforcement, harnesses=None):
    """Репа клиента через init-оркестрацию T/test_enforce.py; профиль —
    _with_machine_deny(minimal_profile) с harnesses=["claude-code"] и
    данным harness_enforcement."""
    profile = _with_machine_deny(_minimal_profile_dict())
    profile["harnesses"] = list(harnesses or ["claude-code"])
    if enforcement:
        profile["harness_enforcement"] = enforcement
    profile["stack"] = {**profile["stack"], "commands": dict(DEFAULT_COMMANDS)}
    root, _rendered = client_repo(tmp_path, profile)
    (root / "Makefile").write_text(".PHONY: test\n\ntest:\n\t@echo ok\n")
    return root


def test_mandatory_missing_config_fails(tmp_path):
    root = _repo_with_snippet(tmp_path, [{"harness": "claude-code", "capabilities": ["path_deny"]}])
    r = _run(root)
    assert r.returncode == 1
    assert ".scaffold/harness/claude-code.md" in r.stdout + r.stderr


def test_optional_missing_config_warns(tmp_path):
    root = _repo_with_snippet(tmp_path, [])
    r = _run(root)
    assert r.returncode == 0
    assert "предупреждение" in r.stdout + r.stderr


def test_snippet_applied_passes(tmp_path):
    root = _repo_with_snippet(tmp_path, [{"harness": "claude-code", "capabilities": ["path_deny"]}])
    snippet = (root / ".scaffold/harness/claude-code.md").read_text(encoding="utf-8")
    settings = root / ".claude/settings.json"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(json.dumps(_fenced_json(snippet)[0]), encoding="utf-8")
    assert _run(root).returncode == 0


def test_mandatory_stale_value_fails(tmp_path):
    """Конфиг есть, но deny-правила из сниппета не совпали: обязательная
    возможность — провал (код 1)."""
    root = _repo_with_snippet(tmp_path, [{"harness": "claude-code", "capabilities": ["path_deny"]}])
    settings = root / ".claude/settings.json"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(
        json.dumps({"permissions": {"deny": ["Edit(./other/**)"]}}), encoding="utf-8"
    )
    r = _run(root)
    assert r.returncode == 1
    assert "path_deny" in r.stdout


def test_unparseable_config_mandatory_fails(tmp_path):
    """Конфиг с комментарием не парсится как строгий JSON: обязательная
    возможность — провал со словами «не проверено»."""
    root = _repo_with_snippet(tmp_path, [{"harness": "claude-code", "capabilities": ["path_deny"]}])
    settings = root / ".claude/settings.json"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(
        '{\n  // комментарий ломает строгий JSON\n  "permissions": {}\n}\n',
        encoding="utf-8",
    )
    r = _run(root)
    assert r.returncode == 1
    assert "не проверено" in r.stdout + r.stderr


def test_unparseable_config_optional_warns(tmp_path):
    """Тот же непарсимый конфиг при необязательной возможности: только
    предупреждение, exit code 0."""
    root = _repo_with_snippet(tmp_path, [])
    settings = root / ".claude/settings.json"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(
        '{\n  // комментарий ломает строгий JSON\n  "permissions": {}\n}\n',
        encoding="utf-8",
    )
    r = _run(root)
    assert r.returncode == 0
    assert "предупреждение" in r.stdout + r.stderr


def test_user_config_checked_only_locally(tmp_path):
    """Конфиг DSH — профиль пользователя, не файл репы: без --local скрипт
    его не читает, печатает строку про «локально» и выходит 0."""
    root = _repo_with_snippet(tmp_path, [], harnesses=["dsh"])
    r = _run(root)
    assert r.returncode == 0
    assert "локально" in r.stdout + r.stderr
    # и репозиторный конфиг dsh не выдумывается: CONFIG_PATH не содержит dsh
    assert not (root / ".dsh").exists()


def test_flow_style_harnesses_fails_loud(tmp_path):
    """Рукописный `harnesses: [claude-code]` (вне диалекта мини-ридера) не
    даёт тихого пропуска проверки: раньше секция просто не находилась и
    CI оставался зелёным при непроверенной обязательной path_deny. Теперь
    — громкий FAIL, код 1."""
    root = _repo_with_snippet(
        tmp_path, [{"harness": "claude-code", "capabilities": ["path_deny"]}]
    )
    profile = root / ".scaffold/scaffold.profile.yaml"
    text = profile.read_text(encoding="utf-8")
    assert "harnesses:\n- claude-code\n" in text  # safe_dump пишет block-style
    profile.write_text(
        text.replace("harnesses:\n- claude-code\n", "harnesses: [claude-code]\n"),
        encoding="utf-8",
    )
    r = _run(root)
    assert r.returncode == 1
    assert "вне диалекта" in r.stdout
    assert "harness_enforcement" in r.stdout


def test_dsh_mandatory_parseable_profile_fails_locally(tmp_path):
    """--local, профиль DSH читается, но значения фрагментов автоматически
    не сверяются: обязательная возможность dsh — провал с «не проверено»
    и путём сниппета (невозможность проверить — не зелёный результат).
    Без --local профиль не читается вовсе: код 0 и «локально»."""
    root = _repo_with_snippet(
        tmp_path, [{"harness": "dsh", "capabilities": ["stop_hook"]}],
        harnesses=["dsh"],
    )
    home = tmp_path / "home"
    (home / ".dsh" / "profiles" / "p").mkdir(parents=True)
    (home / ".dsh" / "profiles" / "p" / "cordis.patch.yml").write_text(
        "model: some-model\nsandbox:\n  mode: workspace-write\n",
        encoding="utf-8",
    )
    r = _run(root, "--local", home=home)
    assert r.returncode == 1
    out = r.stdout + r.stderr
    assert "не проверено" in out
    assert ".scaffold/harness/dsh.md" in out
    r = _run(root, home=home)
    assert r.returncode == 0
    assert "локально" in r.stdout + r.stderr


def test_ok_line_does_not_claim_unchecked_snippets(tmp_path):
    """OK-строка не заявляет сверку, которой не было (дизайн 8: CI не
    заявляет проверку, которую не делал): профиль без harnesses — фразы
    «сниппеты харнессов сверены» нет; после реальной сверки фрагмента с
    конфигом — есть."""
    profile = _minimal_profile_dict()
    profile["stack"] = {**profile["stack"], "commands": dict(DEFAULT_COMMANDS)}
    (tmp_path / "plain").mkdir()
    root, _ = client_repo(tmp_path / "plain", profile)
    (root / "Makefile").write_text(".PHONY: test\n\ntest:\n\t@echo ok\n")
    r = _run(root)
    assert r.returncode == 0
    assert "сниппеты харнессов сверены" not in r.stdout
    assert "не правлены" in r.stdout  # базовая часть OK-строки сохранена

    (tmp_path / "applied").mkdir()
    root2 = _repo_with_snippet(
        tmp_path / "applied",
        [{"harness": "claude-code", "capabilities": ["path_deny"]}],
    )
    snippet = (root2 / ".scaffold/harness/claude-code.md").read_text(encoding="utf-8")
    settings = root2 / ".claude/settings.json"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(json.dumps(_fenced_json(snippet)[0]), encoding="utf-8")
    r = _run(root2)
    assert r.returncode == 0
    assert "сниппеты харнессов сверены" in r.stdout
