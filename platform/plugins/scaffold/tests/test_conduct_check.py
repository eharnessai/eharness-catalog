"""Static conduct audit (conduct Task 5): ``check_conduct()`` in CI mode.

Every scenario — a real subprocess run ``python3 -I
.scaffold/check-scaffold.py`` in a tmp client repo with real git, one run
per row of spec §9's table plus the stage_gates fragment that supplements
``check_snippets``. The repo is built by the same init orchestration as
test_conduct_admit (``conftest.client_repo``): profile with the conduct
target, machine_deny zone, claude-code, commands resolvable anywhere,
manifest LAST; then git init on a non-default branch — CI runs in the
developer's real repo. Task cards are plain files in docs/tasks with the
table rows of task-card.j2. IR mutations reuse the approach of
test_conduct_admit._replace_ir: the IR is rewritten AND the manifest hash
re-stamped, so the test pins exactly the mutating edit, not the sha256
divergence.
"""

import hashlib
import json
import os
import subprocess
import sys

from conftest import (
    ADAPTER_VERSION,
    _fenced_json,
    _minimal_profile_dict,
    _with_machine_deny,
    client_repo,
    drop_manifest_entry,
)
from generators.enforce import render_check_script
from generators.manifest import update
from generators.paths import CHECK_SCRIPT_NAME
from generators.render import TEMPLATE_VERSION, render_all

DEFAULT_COMMANDS = {
    "build": "python3 --version",
    "test": "make test",
    "lint": "python3 -m py_compile svc/api/main.py",
}

IR_REL = ".scaffold/conduct.runtime.json"


def _run(root, *args, home=None):
    """Run the script like CI does; `home` overrides HOME in the subprocess
    env only (no test touches the real HOME)."""
    env = None if home is None else {**os.environ, "HOME": str(home)}
    return subprocess.run(
        [sys.executable, "-I", ".scaffold/check-scaffold.py", *args],
        cwd=root, capture_output=True, text=True, env=env,
    )


def _git_repo(root):
    """git init on a non-default branch + first commit: write_manifest
    refuses the default branch, and the audit's git diff needs a repo."""
    subprocess.run(
        ["git", "init", "-b", "work", str(root)],
        check=True, capture_output=True, text=True,
    )
    git = lambda *args: subprocess.run(  # noqa: E731
        ["git", "-C", str(root), *args],
        check=True, capture_output=True, text=True,
    )
    git("config", "user.email", "ci@example.com")
    git("config", "user.name", "ci")
    git("add", "-A")
    git("commit", "--allow-empty", "-m", "init")


def _git(root, *args):
    """One git command's stdout (check=True)."""
    return subprocess.run(
        ["git", "-C", str(root), *args],
        check=True, capture_output=True, text=True,
    ).stdout


def _commit(root):
    subprocess.run(
        ["git", "-C", str(root), "add", "-A"],
        check=True, capture_output=True, text=True,
    )
    subprocess.run(
        ["git", "-C", str(root), "commit", "-m", "work"],
        check=True, capture_output=True, text=True,
    )


def _repo(tmp_path, *, conduct=True):
    """Client repo: conduct (+ machine_deny zone, claude-code), fresh check
    script, manifest LAST, git on branch `work`."""
    profile = _with_machine_deny(_minimal_profile_dict())
    if conduct:
        profile["targets"] = [*profile["targets"], "conduct"]
    profile["stack"] = {**profile["stack"], "commands": dict(DEFAULT_COMMANDS)}
    root, _rendered = client_repo(tmp_path, profile)
    (root / "Makefile").write_text(".PHONY: test\n\ntest:\n\t@echo ok\n")
    _git_repo(root)
    return root


def _card(root, name="auth-task", state="RUNNING", scope="src/auth/**",
          files_changed="", input_revision="", scope_violations=""):
    """Task card — a plain file in docs/tasks with the rows of task-card.j2."""
    path = root / "docs" / "tasks" / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join([
            f"# Task card {name}",
            "| id |  |",
            "|---|---|",
            f"| state | {state} |",
            f"| write_scope | {scope} |",
            f"| input_revision | {input_revision} |",
            f"| files_changed | {files_changed} |",
            f"| scope_violations | {scope_violations} |",
            "",
        ]),
        encoding="utf-8",
    )
    return path


def _replace_ir(root, mutate):
    """Rewrite the IR with the manifest hash re-stamped (approach of
    test_conduct_admit._replace_ir): the test pins exactly the mutating
    edit, not the sha256 divergence."""
    ir_path = root / IR_REL
    ir = json.loads(ir_path.read_text(encoding="utf-8"))
    old_hash = "sha256:" + hashlib.sha256(ir_path.read_bytes()).hexdigest()
    mutate(ir)
    text = json.dumps(ir, ensure_ascii=False, indent=2) + "\n"
    ir_path.write_text(text, encoding="utf-8")
    manifest = root / ".scaffold/scaffold.manifest.yaml"
    manifest_text = manifest.read_text(encoding="utf-8")
    assert old_hash in manifest_text
    new_hash = "sha256:" + hashlib.sha256(text.encode()).hexdigest()
    manifest.write_text(manifest_text.replace(old_hash, new_hash), encoding="utf-8")


def _paste_hook(root):
    settings = root / ".claude/settings.json"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(json.dumps({
        "hooks": {"PreToolUse": [{"matcher": "Edit|Write", "hooks": [
            {"type": "command",
             "command": "python3 -I "
                        '"$CLAUDE_PROJECT_DIR/.scaffold/check-scaffold.py" '
                        "--admit"},
        ]}]},
    }), encoding="utf-8")


# ── IR absent: conduct is off ────────────────────────────────────────────────


def test_check_without_ir_output_unchanged(tmp_path):
    """No IR — conduct is off: the OK line stays byte-identical, nothing
    conduct-related is printed, exit 0."""
    profile = _minimal_profile_dict()
    profile["stack"] = {**profile["stack"], "commands": dict(DEFAULT_COMMANDS)}
    root, _ = client_repo(tmp_path, profile)
    (root / "Makefile").write_text(".PHONY: test\n\ntest:\n\t@echo ok\n")
    r = _run(root)
    assert r.returncode == 0
    assert r.stdout.strip() == (
        "check-scaffold: OK — ссылки навигации живы, команды профиля "
        "резолвятся, файлы манифеста не правлены, реестр evidence цел"
    )
    assert "conduct" not in r.stdout


def test_stale_hook_fails(tmp_path):
    """IR absent, but .claude/settings.json still calls the hook: incident
    stale_hook (spec §9, §13) — exit 1."""
    root = _repo(tmp_path, conduct=False)
    settings = root / ".claude/settings.json"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(json.dumps({
        "hooks": {"PreToolUse": [{"matcher": "Edit|Write", "hooks": [
            {"type": "command",
             "command": "python3 -I "
                        '"$CLAUDE_PROJECT_DIR/.scaffold/check-scaffold.py" '
                        "--admit"},
        ]}]},
    }), encoding="utf-8")
    r = _run(root)
    assert r.returncode == 1
    assert "INCIDENT stale_hook" in r.stdout


def test_stale_hook_needs_one_command_with_both_parts(tmp_path):
    """`check-scaffold.py` and `--admit` in DIFFERENT strings of the
    config — no stale_hook: the incident fires only when one command
    string carries both (review carry-over to Task 6); the whole-text
    check fired on any co-occurrence in the file. A real hook command
    still fails (the previous test pins that half)."""
    root = _repo(tmp_path, conduct=False)
    settings = root / ".claude/settings.json"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(json.dumps({
        "hooks": {"PreToolUse": [{"matcher": "Edit|Write", "hooks": [
            {"type": "command",
             "command": "python3 -I .scaffold/check-scaffold.py"},
        ]}]},
        "notes": ["--admit режим описан в ai/conduct.md"],
    }), encoding="utf-8")
    r = _run(root)
    assert r.returncode == 0
    assert "INCIDENT" not in r.stdout


def test_check_retired_ir_reports_stale_hook_only(tmp_path):
    """Retired IR — the file is on disk but no longer in the manifest
    (conduct switched off through update): «IR absent» everywhere is
    file-missing OR not-in-manifest. With the hook still pasted — exit 1
    with stale_hook and NO ir.integrity and NO summary line; without the
    hook — exit 0 with nothing conduct-related at all (spec §9, §13)."""
    for name, paste_hook in (("hook", True), ("no-hook", False)):
        (tmp_path / name).mkdir()
        root = _repo(tmp_path / name)
        drop_manifest_entry(root, IR_REL)
        assert (root / IR_REL).is_file()
        if paste_hook:
            _paste_hook(root)
        r = _run(root)
        assert "conduct: карточек=" not in r.stdout, name
        if paste_hook:
            assert r.returncode == 1, name
            assert "INCIDENT stale_hook" in r.stdout, name
            assert "ir.integrity" not in r.stdout, name
        else:
            assert r.returncode == 0, name
            assert "INCIDENT" not in r.stdout, name
            assert "conduct: карточек=" not in r.stdout, name


def test_update_turning_conduct_off_leaves_hook_harmless(tmp_path):
    """The migration path (spec §13): a client repo built with conduct
    through the real write_manifest, then the real update() with the same
    profile minus conduct from targets. Both files retire (stay on disk,
    out of the manifest), and afterwards --admit lets an Edit through
    (exit 0 — before the fix every edit was denied with ir.integrity) and
    the CI mode without a pasted hook exits 0."""
    profile = _with_machine_deny(_minimal_profile_dict())
    profile["targets"] = [*profile["targets"], "conduct"]
    profile["stack"] = {**profile["stack"], "commands": dict(DEFAULT_COMMANDS)}
    root, _rendered = client_repo(tmp_path, profile)
    (root / "Makefile").write_text(".PHONY: test\n\ntest:\n\t@echo ok\n")
    off = dict(profile)
    off["targets"] = [t for t in off["targets"] if t != "conduct"]
    fresh = render_all(off, {}, TEMPLATE_VERSION)
    fresh[CHECK_SCRIPT_NAME] = render_check_script(TEMPLATE_VERSION)
    report = update(str(root), fresh, off, ADAPTER_VERSION, TEMPLATE_VERSION)
    assert report.conflicts == []
    assert IR_REL in {a.path for a in report.retired}
    assert (root / IR_REL).is_file()
    r = subprocess.run(
        [sys.executable, "-I", ".scaffold/check-scaffold.py", "--admit"],
        cwd=root, capture_output=True, text=True,
        input=json.dumps({
            "tool_name": "Edit",
            "tool_input": {
                "file_path": str(root / "src/x.py"),
                "old_string": "a",
                "new_string": "b",
            },
        }),
    )
    assert r.returncode == 0
    assert r.stderr == ""
    r = _run(root)
    assert r.returncode == 0
    assert "INCIDENT" not in r.stdout
    assert "conduct: карточек=" not in r.stdout


def test_forged_submitted_card_probe(tmp_path):
    """The review's probe, end to end. Half 1 (the fix): a card minted
    straight in SUBMITTED with write_scope `**` is denied by the hook —
    the transition gate. Half 2 (the accepted limit, spec §15): the same
    card placed on disk BYPASSING the hook (shell) plus an out-of-scope
    commit — CI's delivery audit trusts the card state on disk, counts the
    forged scope as allowed and therefore does NOT report
    write_outside_scope; this asserts the stated shell-bypass limit, not a
    guarantee."""
    root = _repo(tmp_path)
    forged = (
        "# Task card forged\n"
        "| id |  |\n|---|---|\n"
        "| state | SUBMITTED |\n"
        "| write_scope | ** |\n"
        "| input_revision |  |\n"
    )
    r = subprocess.run(
        [sys.executable, "-I", ".scaffold/check-scaffold.py", "--admit"],
        cwd=root, capture_output=True, text=True,
        input=json.dumps({
            "tool_name": "Write",
            "tool_input": {
                "file_path": str(root / "docs/tasks/forged.md"),
                "content": forged,
            },
        }),
    )
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr
    # Half 2: the shell-bypass limit — the card lands past the hook.
    (root / "docs" / "tasks" / "forged.md").write_text(
        forged, encoding="utf-8"
    )
    (root / "web").mkdir()
    (root / "web/app.py").write_text("x\n", encoding="utf-8")
    _commit(root)
    r = _run(root)
    assert r.returncode == 0
    assert "INCIDENT" not in r.stdout
    assert "write_outside_scope" not in r.stdout
    assert "conduct: карточек=1 активных=1 инцидентов=0" in r.stdout


# ── ir.integrity ─────────────────────────────────────────────────────────────


def test_ir_bad_schema_fails(tmp_path):
    """The IR parses and even matches the manifest hash (re-stamped), but
    the schema is foreign — incident ir.integrity, exit 1."""
    root = _repo(tmp_path)

    def mutate(ir):
        ir["schema"] = "scaffold-conduct/0"

    _replace_ir(root, mutate)
    r = _run(root)
    assert r.returncode == 1
    assert "INCIDENT ir.integrity" in r.stdout


def test_ir_tamper_fails(tmp_path):
    """The IR on disk was edited by hand: sha256 does not match the manifest
    — incident ir.integrity, exit 1."""
    root = _repo(tmp_path)
    ir_path = root / IR_REL
    ir_path.write_text(
        ir_path.read_text(encoding="utf-8").replace("minimal-client", "evil"),
        encoding="utf-8",
    )
    r = _run(root)
    assert r.returncode == 1
    assert "INCIDENT ir.integrity" in r.stdout


def test_ir_unknown_vocabulary_fails(tmp_path):
    """A closed vocabulary of the IR is violated — one case each for source,
    effect, tool and mechanism: incident ir.integrity, exit 1."""
    cases = {
        "source": lambda ir: ir["rules"][0].__setitem__("source", "magic"),
        "effect": lambda ir: ir["rules"][0].__setitem__("effect", "block"),
        "tool": lambda ir: ir["rules"][0].__setitem__("tool", "shell"),
        "mechanism": lambda ir: ir["harnesses"]["claude-code"].__setitem__(
            "write.needs_running_card@core", "telepathy",
        ),
    }
    for name, mutate in cases.items():
        (tmp_path / name).mkdir()
        root = _repo(tmp_path / name)
        _replace_ir(root, mutate)
        r = _run(root)
        assert r.returncode == 1, name
        assert "INCIDENT ir.integrity" in r.stdout, name


def test_ir_missing_core_rule_fails(tmp_path):
    """A core rule is missing from the IR (write.deny_zone removed, hash
    re-stamped): incident ir.integrity — a quiet weakening is impossible."""
    root = _repo(tmp_path)

    def mutate(ir):
        ir["rules"] = [
            rule for rule in ir["rules"] if rule.get("id") != "write.deny_zone"
        ]

    _replace_ir(root, mutate)
    r = _run(root)
    assert r.returncode == 1
    assert "INCIDENT ir.integrity" in r.stdout


def test_ir_without_harnesses_key_fails(tmp_path):
    """The IR lacks the `harnesses` key entirely (hash re-stamped) —
    incident ir.integrity like every other missing key: a missing key must
    not default to «механизмы не проверены» (review carry-over to Task 6;
    the real IR always carries the key, even for no harnesses)."""
    root = _repo(tmp_path)
    _replace_ir(root, lambda ir: ir.pop("harnesses"))
    r = _run(root)
    assert r.returncode == 1
    assert "INCIDENT ir.integrity" in r.stdout


def test_audit_cards_has_no_dead_card_id():
    """`card_id` was assigned in ``_audit_cards``' active loop and never
    read there — the real use lives in ``_audit_write_outside_scope``
    (review carry-over to Task 6): the generated script carries no dead
    assignment in the card audit."""
    script = render_check_script(TEMPLATE_VERSION)
    body = script.split("def _audit_cards(", 1)[1].split(
        "def _git_diff_paths(", 1
    )[0]
    assert "card_id" not in body


# ── cards ────────────────────────────────────────────────────────────────────


def test_card_state_invalid_fails(tmp_path):
    """A card state outside card.states — incident card.state, exit 1."""
    root = _repo(tmp_path)
    _card(root, state="BOGUS")
    r = _run(root)
    assert r.returncode == 1
    assert "INCIDENT card.state" in r.stdout


def test_write_scope_missing_fails(tmp_path):
    """An active card with an empty write_scope — incident
    write_scope_missing, exit 1."""
    root = _repo(tmp_path)
    _card(root, scope="")
    r = _run(root)
    assert r.returncode == 1
    assert "INCIDENT write_scope_missing" in r.stdout


def test_self_reported_out_of_scope_fails(tmp_path):
    """A files_changed element outside the card's write_scope — incident
    self_reported_out_of_scope naming the path, exit 1."""
    root = _repo(tmp_path)
    _card(root, files_changed="web/app.py")
    r = _run(root)
    assert r.returncode == 1
    assert "INCIDENT self_reported_out_of_scope" in r.stdout
    assert "web/app.py" in r.stdout


def test_scope_violations_reported(tmp_path):
    """A non-empty scope_violations row — the weakest channel, but printed
    as an incident until the owner clears it (spec §10), exit 1."""
    root = _repo(tmp_path)
    _card(root, scope_violations="write.needs_running_card web/app.py")
    r = _run(root)
    assert r.returncode == 1
    assert "INCIDENT scope_violations" in r.stdout
    assert "web/app.py" in r.stdout


# ── delivery (write_outside_scope) ───────────────────────────────────────────


def test_write_outside_scope_detects_commit_outside_scope(tmp_path):
    """A commit after the card's input_revision touching a path outside
    every allowed set — incident write_outside_scope, exit 1."""
    root = _repo(tmp_path)
    base = _git(root, "rev-parse", "HEAD").strip()
    _card(root, input_revision=base)
    (root / "web").mkdir()
    (root / "web/app.py").write_text("x\n", encoding="utf-8")
    _commit(root)
    r = _run(root)
    assert r.returncode == 1
    assert "INCIDENT write_outside_scope" in r.stdout
    assert "web/app.py" in r.stdout


def test_write_outside_scope_allows_manifest_service_and_other_active_cards(tmp_path):
    """The allowed set: manifest paths (AGENTS.md), the service zone
    (docs/tasks/**) and another active card's write_scope (src/api/**).
    The edited AGENTS.md fails the hash check — a separate check for a
    hand-edited generated file — but write_outside_scope must NOT report
    any of the three paths."""
    root = _repo(tmp_path)
    base = _git(root, "rev-parse", "HEAD").strip()
    _card(root, name="auth-task", input_revision=base)
    _card(root, name="api-task", scope="src/api/**", input_revision=base)
    (root / "src/api").mkdir(parents=True, exist_ok=True)
    (root / "src/api/x.go").write_text("package api\n", encoding="utf-8")
    agents = root / "AGENTS.md"
    agents.write_text(
        agents.read_text(encoding="utf-8") + "\n<!-- local note -->\n",
        encoding="utf-8",
    )
    _commit(root)
    r = _run(root)
    assert r.returncode == 1
    assert "INCIDENT" not in r.stdout
    # The only failure is the hash of the hand-edited AGENTS.md.
    assert "[FAIL] файлы манифеста" in r.stdout


def test_write_outside_scope_unresolvable_revision_skips(tmp_path):
    """An input_revision that does not resolve: the write_outside_scope row
    is skipped, not failed (spec §9) — exit 0."""
    root = _repo(tmp_path)
    _card(root, input_revision="deadbeef00deadbeef00deadbeef00deadbeef00")
    r = _run(root)
    assert r.returncode == 0
    assert "INCIDENT" not in r.stdout


def test_summary_line_counts(tmp_path):
    """The summary line counts all cards, the active ones (RUNNING and
    SUBMITTED) and the incidents — printed in the FAIL output too."""
    root = _repo(tmp_path)
    _card(root, name="auth-task", state="RUNNING", files_changed="web/app.py")
    _card(root, name="api-task", state="SUBMITTED", scope="src/api/**")
    _card(root, name="old-task", state="PLANNED")
    r = _run(root)
    assert r.returncode == 1
    assert "conduct: карточек=3 активных=2 инцидентов=1" in r.stdout


# ── stage_gates fragment (supplements check_snippets) ────────────────────────


def _merged_config(snippet_text):
    """The repo config a diligent human would paste: every fenced fragment
    of the snippet merged into one JSON (permissions by key, the rest as is)."""
    merged = {}
    permissions = {}
    for block in _fenced_json(snippet_text):
        for key, value in block.items():
            if key == "permissions":
                permissions.update(value)
            else:
                merged[key] = value
    if permissions:
        merged["permissions"] = permissions
    return merged


def test_stage_gates_missing_config_warns(tmp_path):
    """The snippet carries stage_gates, the config is absent: one warning
    line `conduct: хук не активирован` — the human decides; never a
    failure, exit 0."""
    root = _repo(tmp_path)
    snippet = (root / ".scaffold/harness/claude-code.md").read_text(
        encoding="utf-8"
    )
    assert "## stage_gates" in snippet
    assert not (root / ".claude/settings.json").exists()
    r = _run(root)
    assert r.returncode == 0
    assert "conduct: хук не активирован" in r.stdout
    assert "INCIDENT" not in r.stdout


def test_stage_gates_stale_config_fails(tmp_path):
    """The config exists but the stage_gates fragment did not get into it —
    failure conduct.snippet, exit 1."""
    root = _repo(tmp_path)
    settings = root / ".claude/settings.json"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(
        json.dumps({"permissions": {"deny": ["Edit(./other/**)"]}}),
        encoding="utf-8",
    )
    r = _run(root)
    assert r.returncode == 1
    assert "INCIDENT conduct.snippet" in r.stdout


def test_stage_gates_applied_passes(tmp_path):
    """The human pasted every fragment of the snippet into the config: exit
    0, the comparison is real (the OK line claims it) and the summary line
    is printed in the OK output too."""
    root = _repo(tmp_path)
    snippet = (root / ".scaffold/harness/claude-code.md").read_text(
        encoding="utf-8"
    )
    settings = root / ".claude/settings.json"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(json.dumps(_merged_config(snippet)), encoding="utf-8")
    r = _run(root)
    assert r.returncode == 0
    assert "INCIDENT" not in r.stdout
    assert "сниппеты харнессов сверены" in r.stdout
    assert "conduct: карточек=0 активных=0 инцидентов=0" in r.stdout
