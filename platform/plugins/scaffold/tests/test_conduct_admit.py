"""Hook mode of the check script (conduct Task 4): `--admit`.

Every scenario — a real subprocess run `python3 -I .scaffold/check-scaffold.py
--admit` in a tmp client repo with real git: call JSON on stdin, `exit 0` —
do not block, `exit 2` + stderr — reject (spec §8, step order is substantial).
The repo is built by the same init orchestration as in
test_enforce_snippets (conftest.client_repo): profile with the conduct
target, machine_deny zone, claude-code, commands resolvable on any machine,
manifest last; then git init on a non-default branch — the hook runs in the
developer's real repo. Task cards are plain files in docs/tasks with the
table rows of task-card.j2.
"""

import hashlib
import json
import subprocess
import sys

from conftest import (
    _minimal_profile_dict,
    _with_machine_deny,
    client_repo,
    drop_manifest_entry,
)

DEFAULT_COMMANDS = {
    "build": "python3 --version",
    "test": "make test",
    "lint": "python3 -m py_compile svc/api/main.py",
}

IR_REL = ".scaffold/conduct.runtime.json"


def _git_repo(root):
    """git init on a non-default branch + first commit: write_manifest
    refuses the default branch, and the hook must see a repo like a real
    developer's."""
    subprocess.run(
        ["git", "init", "-b", "work", str(root)],
        check=True, capture_output=True, text=True,
    )

    def git(*args):
        subprocess.run(
            ["git", "-C", str(root), *args],
            check=True, capture_output=True, text=True,
        )

    git("config", "user.email", "ci@example.com")
    git("config", "user.name", "ci")
    git("add", "-A")
    git("commit", "--allow-empty", "-m", "init")


def _repo(tmp_path, *, conduct=True):
    """Client repo: profile with conduct + machine_deny zone, claude-code,
    fresh check script, manifest LAST, git on branch `work`."""
    profile = _with_machine_deny(_minimal_profile_dict())
    if conduct:
        profile["targets"] = [*profile["targets"], "conduct"]
    profile["stack"] = {**profile["stack"], "commands": dict(DEFAULT_COMMANDS)}
    root, _rendered = client_repo(tmp_path, profile)
    (root / "Makefile").write_text(".PHONY: test\n\ntest:\n\t@echo ok\n")
    _git_repo(root)
    return root


def _card(root, name="auth-task", state="RUNNING", scope="src/auth/**"):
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
            "| scope_violations |  |",
            "",
        ]),
        encoding="utf-8",
    )
    return path


def _replace_ir(root, mutate):
    """Перезапись IR с обновлённым хешем в манифесте: проверяется ровно
    мутирующая правка, а не расхождение sha256."""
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


def _admit(root, payload=None, *, cwd=None, raw=None):
    """Hook call: stdin — JSON of the call (or raw text), cwd — the session
    directory of the harness. The script itself is started by an absolute
    path, like the hook does ($CLAUDE_PROJECT_DIR/.scaffold/...)."""
    return subprocess.run(
        [sys.executable, "-I", str(root / ".scaffold/check-scaffold.py"), "--admit"],
        cwd=str(cwd or root),
        input=raw if raw is not None else json.dumps(payload),
        capture_output=True, text=True,
    )


def _write(path, content="x\n"):
    return {
        "tool_name": "Write",
        "tool_input": {"file_path": str(path), "content": content},
    }


def _edit(path, new_string, old_string="old"):
    return {
        "tool_name": "Edit",
        "tool_input": {
            "file_path": str(path),
            "old_string": old_string,
            "new_string": new_string,
        },
    }


# ── step 1: IR integrity, stdin ───────────────────────────────────────────────


def test_admit_no_ir_allows(tmp_path):
    """No IR — conduct is off: exit 0, and not a single CI check is run or
    printed (mode --admit is silent on stdout)."""
    root = _repo(tmp_path, conduct=False)
    r = _admit(root, _write(root / "src/auth/x.py"))
    assert r.returncode == 0
    assert r.stdout == ""
    assert r.stderr == ""


def test_admit_retired_ir_allows(tmp_path):
    """Retire drops the IR from the manifest but leaves the file on disk:
    «IR absent» everywhere is file-missing OR not-in-manifest — conduct is
    off, exit 0 (spec §8 step 1, §13; before the fix this denied every
    Edit/Write with ir.integrity)."""
    root = _repo(tmp_path)
    drop_manifest_entry(root, IR_REL)
    assert (root / IR_REL).is_file()
    r = _admit(root, _write(root / "src/auth/x.py"))
    assert r.returncode == 0
    assert r.stderr == ""


def test_admit_stdin_not_json_denies(tmp_path):
    """stdin is not JSON — fail-closed, rule ir.integrity."""
    root = _repo(tmp_path)
    r = _admit(root, raw="not json { at all")
    assert r.returncode == 2
    assert "ir.integrity" in r.stderr


def test_admit_ir_tampered_denies(tmp_path):
    """The IR on disk was edited by hand: sha256 didn't match the manifest —
    reject ir.integrity."""
    root = _repo(tmp_path)
    ir_path = root / IR_REL
    ir_path.write_text(
        ir_path.read_text(encoding="utf-8").replace("minimal-client", "evil"),
        encoding="utf-8",
    )
    r = _admit(root, _write(root / "src/auth/x.py"))
    assert r.returncode == 2
    assert "ir.integrity" in r.stderr


def test_admit_ir_bad_schema_denies(tmp_path):
    """The IR parses and even matches the hash (the hash was recomputed in the
    manifest), but the schema is foreign — still ir.integrity."""
    root = _repo(tmp_path)

    def mutate(ir):
        ir["schema"] = "scaffold-conduct/0"

    _replace_ir(root, mutate)
    r = _admit(root, _write(root / "src/auth/x.py"))
    assert r.returncode == 2
    assert "ir.integrity" in r.stderr


def test_admit_ir_without_owner_states_denies(tmp_path):
    """The IR lacks card.owner_only_states (the hash matches the manifest):
    no IR key defaults in the permissive direction — ir.integrity."""
    root = _repo(tmp_path)

    def mutate(ir):
        del ir["card"]["owner_only_states"]

    _replace_ir(root, mutate)
    r = _admit(root, _write(root / "src/auth/x.py"))
    assert r.returncode == 2
    assert "ir.integrity" in r.stderr


def test_admit_ir_missing_core_rule_denies(tmp_path):
    """A core rule is missing from the IR (write.deny_zone removed, hash
    re-stamped): fail-closed — ir.integrity, never a quiet weakening (the
    deny zone would silently stop guarding)."""
    root = _repo(tmp_path)

    def mutate(ir):
        ir["rules"] = [
            rule for rule in ir["rules"] if rule.get("id") != "write.deny_zone"
        ]

    _replace_ir(root, mutate)
    r = _admit(root, _write(root / "vendor/lib/a.go"))
    assert r.returncode == 2
    assert r.stderr.splitlines()[0].startswith("conduct: DENY [ir.integrity]")


def test_admit_ir_scope_frozen_without_states_denies(tmp_path):
    """card.scope_frozen with an empty states list freezes nothing: the IR
    is broken, fail-closed — ir.integrity."""
    root = _repo(tmp_path)

    def mutate(ir):
        for rule in ir["rules"]:
            if rule.get("id") == "card.scope_frozen":
                rule["states"] = []

    _replace_ir(root, mutate)
    r = _admit(root, _write(root / "docs/tasks/new-card.md"))
    assert r.returncode == 2
    assert r.stderr.splitlines()[0].startswith("conduct: DENY [ir.integrity]")


def test_admit_ir_without_agent_transitions_denies(tmp_path):
    """The IR lacks card.agent_transitions entirely, or carries an empty
    list (hash re-stamped): the transition gate would be mute — fail-closed,
    ir.integrity (spec §8 step 1, final review)."""
    root = _repo(tmp_path)
    for name, mutate in (
        ("absent", lambda ir: ir["card"].pop("agent_transitions")),
        ("empty", lambda ir: ir["card"].__setitem__("agent_transitions", [])),
        (
            "bad-pair",
            lambda ir: ir["card"].__setitem__("agent_transitions", ["RUNNING"]),
        ),
    ):
        (tmp_path / name).mkdir()
        repo = _repo(tmp_path / name)
        _replace_ir(repo, mutate)
        r = _admit(
            repo, _write(repo / "docs/tasks/new-card.md", "| state | PLANNED |")
        )
        assert r.returncode == 2, name
        assert "ir.integrity" in r.stderr, name


def test_admit_ir_core_rule_without_core_source_denies(tmp_path):
    """Symmetry with the CI audit (final review, Minor): the hook also
    requires every core rule to carry source: core — a re-sourced core rule
    must not silently weaken the hook."""
    root = _repo(tmp_path)

    def mutate(ir):
        for rule in ir["rules"]:
            if rule.get("id") == "card.owner_only_state":
                rule["source"] = "profile-override"

    _replace_ir(root, mutate)
    r = _admit(root, _write(root / "docs/tasks/new-card.md"))
    assert r.returncode == 2
    assert "ir.integrity" in r.stderr


def test_admit_ir_owner_states_without_running_denies(tmp_path):
    """Symmetry with the CI audit's core checks (final review, Minor):
    RUNNING must be among card.owner_only_states, or the hook would let an
    agent write the status that admits records itself."""
    root = _repo(tmp_path)

    def mutate(ir):
        ir["card"]["owner_only_states"] = ["ACCEPTED"]

    _replace_ir(root, mutate)
    r = _admit(root, _write(root / "docs/tasks/new-card.md"))
    assert r.returncode == 2
    assert "ir.integrity" in r.stderr


def test_admit_malformed_payload_denies_integrity(tmp_path):
    """A malformed call — no file_path / not a string, content of Write or
    old_string/new_string of Edit is not a string — ir.integrity,
    not a borrowed rule."""
    root = _repo(tmp_path)
    src = str(root / "src/auth/x.py")
    cases = [
        {"tool_name": "Write", "tool_input": {"content": "x\n"}},
        {"tool_name": "Write", "tool_input": {"file_path": 5, "content": "x\n"}},
        {"tool_name": "Write", "tool_input": {"file_path": src, "content": 42}},
        {"tool_name": "Edit", "tool_input": {"file_path": src, "old_string": "a"}},
        {
            "tool_name": "Edit",
            "tool_input": {"file_path": src, "old_string": 1, "new_string": "b"},
        },
    ]
    for payload in cases:
        r = _admit(root, payload)
        assert r.returncode == 2, payload["tool_input"]
        assert "ir.integrity" in r.stderr
        assert "needs_running_card" not in r.stderr


# ── step 2: tool ─────────────────────────────────────────────────────────────


def test_admit_non_file_tool_allows(tmp_path):
    """Only Edit and Write are admitted: Bash, Read, NotebookEdit — exit 0,
    even for a path from the deny zone."""
    root = _repo(tmp_path)
    payloads = [
        {"tool_name": "Bash", "tool_input": {"command": "cat .scaffold/x"}},
        {"tool_name": "Read", "tool_input": {"file_path": str(root / ".scaffold/x")}},
        {"tool_name": "NotebookEdit", "tool_input": {"file_path": str(root / "n.ipynb")}},
    ]
    for payload in payloads:
        r = _admit(root, payload)
        assert r.returncode == 0, payload["tool_name"]
        assert r.stderr == ""


# ── step 3: path outside the repo, deny zones ────────────────────────────────


def test_admit_deny_zone(tmp_path):
    """Deny zones: .git, .scaffold (core) and the profile machine_deny zone."""
    root = _repo(tmp_path)
    for rel in (".git/config", ".scaffold/x", "vendor/lib/a.go"):
        r = _admit(root, _write(root / rel))
        assert r.returncode == 2, rel
        assert "write.deny_zone" in r.stderr, rel


def test_admit_path_outside_repo_allows(tmp_path):
    """A path outside the repo is not our jurisdiction: exit 0, even if by
    name it is in a deny zone."""
    root = _repo(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    r = _admit(root, _write(outside / "vendor/secret.go"))
    assert r.returncode == 0


def test_admit_deny_zone_hint_of_the_matching_rule(tmp_path):
    """The remediation hint of a deny-zone denial names the rule whose
    paths cover the path (final review, Minor): a profile-zone denial gets
    the profile hint, the core zones still get the core one."""
    root = _repo(tmp_path)
    r = _admit(root, _write(root / "vendor/lib/a.go"))
    assert r.returncode == 2
    assert "write.deny_zone" in r.stderr
    assert "профил" in r.stderr
    r = _admit(root, _write(root / ".scaffold/x"))
    assert r.returncode == 2
    assert "служебные" in r.stderr


# ── step 4: service zone and owner-only statuses ─────────────────────────────


def test_admit_service_zone_allows(tmp_path):
    """A new card in docs/tasks with a non-owner status is written freely."""
    root = _repo(tmp_path)
    r = _admit(root, _write(root / "docs/tasks/new-card.md", "| state | PLANNED |"))
    assert r.returncode == 0


def test_admit_owner_state_via_edit_denied(tmp_path):
    """Edit does not transfer the card to RUNNING (PLANNED->RUNNING)
    or to ACCEPTED (SUBMITTED->ACCEPTED) — owner only."""
    root = _repo(tmp_path)
    planned = _card(root, "planned", state="PLANNED")
    r = _admit(root, _edit(planned, "| state | RUNNING |", "| state | PLANNED |"))
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr
    submitted = _card(root, "submitted", state="SUBMITTED")
    r = _admit(root, _edit(submitted, "| state | ACCEPTED |", "| state | SUBMITTED |"))
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr


def test_admit_owner_state_via_write_denied(tmp_path):
    """Write of the whole card with state RUNNING over PLANNED on disk —
    reject as well."""
    root = _repo(tmp_path)
    card = _card(root, state="PLANNED")
    content = card.read_text(encoding="utf-8").replace(
        "| state | PLANNED |", "| state | RUNNING |"
    )
    r = _admit(root, _write(card, content))
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr


def test_admit_new_card_in_running_denied(tmp_path):
    """A new card is immediately written in RUNNING: the current state on
    disk is missing — a different one, reject."""
    root = _repo(tmp_path)
    r = _admit(root, _write(root / "docs/tasks/self.md", "| state | RUNNING |"))
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr


def test_admit_new_card_in_submitted_denied(tmp_path):
    """A card minted straight in SUBMITTED with write_scope `**` (the
    review's forgery): SUBMITTED is not owner-only, so the transition gate
    rejects it — the agent creates cards only in card.initial_state
    (PLANNED). Without the gate the CI delivery audit would count the
    forged scope as allowed."""
    root = _repo(tmp_path)
    r = _admit(root, _write(
        root / "docs/tasks/forged.md",
        "| state | SUBMITTED |\n| write_scope | ** |",
    ))
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr


def test_admit_planned_to_submitted_denied(tmp_path):
    """PLANNED->SUBMITTED skips the owner's RUNNING: not in
    card.agent_transitions — reject."""
    root = _repo(tmp_path)
    card = _card(root, state="PLANNED")
    r = _admit(root, _edit(card, "| state | SUBMITTED |", "| state | PLANNED |"))
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr


def test_admit_owner_state_via_partial_edit_denied(tmp_path):
    """An Edit replaces only the value cell or the bare word: the state is
    taken from the content after the edit — entering RUNNING is a reject
    even without a full state row in new_string."""
    root = _repo(tmp_path)
    card = _card(root, state="PLANNED")
    r = _admit(root, _edit(card, "| RUNNING |", "| PLANNED |"))
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr
    bare = _card(root, "bare", state="PLANNED")
    r = _admit(root, _edit(bare, "RUNNING", "PLANNED"))
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr


def test_admit_edit_old_string_not_found_denied(tmp_path):
    """old_string is not in the file — the edit is undefined: fail-closed,
    reject card.owner_only_state."""
    root = _repo(tmp_path)
    card = _card(root, state="PLANNED")
    r = _admit(root, _edit(card, "| state | RUNNING |", old_string="no such line"))
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr


def test_admit_scope_change_on_running_card_denied(tmp_path):
    """Freezing of write_scope (card.scope_frozen): an agent does not widen
    `src/auth/**` to `**` on a card in RUNNING (Edit of a row), SUBMITTED
    or ACCEPTED (Write of the whole card) — otherwise every next write is
    admitted. The scope line names the frozen scope."""
    for state in ("RUNNING", "SUBMITTED", "ACCEPTED"):
        (tmp_path / state.lower()).mkdir()
        root = _repo(tmp_path / state.lower())
        card = _card(root, state=state)
        widened = card.read_text(encoding="utf-8").replace(
            "| write_scope | src/auth/** |", "| write_scope | ** |"
        )
        if state == "RUNNING":
            r = _admit(root, _edit(card, "| write_scope | ** |", "| write_scope | src/auth/** |"))
        else:
            r = _admit(root, _write(card, widened))
        assert r.returncode == 2, state
        assert "card.scope_frozen" in r.stderr, state
        assert "src/auth/**" in r.stderr, state


def test_admit_scope_change_on_planned_or_changes_requested_allowed(tmp_path):
    """A card in PLANNED or CHANGES_REQUESTED is not frozen: an edit of
    write_scope (before the owner puts it in RUNNING) is allowed."""
    for state in ("PLANNED", "CHANGES_REQUESTED"):
        (tmp_path / state.lower()).mkdir()
        root = _repo(tmp_path / state.lower())
        card = _card(root, state=state)
        widened = card.read_text(encoding="utf-8").replace(
            "| write_scope | src/auth/** |", "| write_scope | ** |"
        )
        r = _admit(root, _write(card, widened))
        assert r.returncode == 0, state


def test_admit_state_idempotent_allows(tmp_path):
    """The status on disk is already RUNNING, the edit enters the same —
    the state is not «different», allowed."""
    root = _repo(tmp_path)
    card = _card(root, state="RUNNING")
    r = _admit(root, _edit(card, "| state | RUNNING |", "| state | RUNNING |"))
    assert r.returncode == 0


def test_admit_state_removal_allowed(tmp_path):
    """Removing the state row leaves the card without a state — not active,
    access does not grow: allowed (spec §6.1, §8 step 4)."""
    root = _repo(tmp_path)
    card = _card(root, state="RUNNING")
    r = _admit(root, _edit(card, "", "| state | RUNNING |\n"))
    assert r.returncode == 0


def test_admit_running_to_submitted_allowed(tmp_path):
    """RUNNING->SUBMITTED is the implementer's transition (the only pair in
    card.agent_transitions), not owner-only: allowed."""
    root = _repo(tmp_path)
    card = _card(root, state="RUNNING")
    r = _admit(root, _edit(card, "| state | SUBMITTED |", "| state | RUNNING |"))
    assert r.returncode == 0


def test_admit_submitted_to_running_denied(tmp_path):
    """SUBMITTED->RUNNING is the owner's (only PLANNED->RUNNING leads back):
    RUNNING is owner-only — reject."""
    root = _repo(tmp_path)
    card = _card(root, state="SUBMITTED")
    r = _admit(root, _edit(card, "| state | RUNNING |", "| state | SUBMITTED |"))
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr


def test_admit_round_trip_running_planned_widen_submitted_denied(tmp_path):
    """The review's round trip RUNNING -> PLANNED -> widen -> SUBMITTED,
    three successive hook calls (the disk is advanced by hand between them,
    since a rejected edit never lands). Spec §6.1 gives the agent only the
    PLANNED creation and RUNNING -> SUBMITTED — every other transition is
    the owner's — so the demotion RUNNING -> PLANNED is denied already at
    the round trip's first step; the scope widening on a PLANNED card (not
    frozen) stays allowed, and the forged delivery PLANNED -> SUBMITTED is
    denied too."""
    (tmp_path / "roundtrip").mkdir()
    root = _repo(tmp_path / "roundtrip")
    card = _card(root, state="RUNNING")
    r = _admit(root, _edit(card, "| state | PLANNED |", "| state | RUNNING |"))
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr
    # The shell would have landed step 1; the next two hook calls see it.
    card.write_text(
        card.read_text(encoding="utf-8").replace(
            "| state | RUNNING |", "| state | PLANNED |"
        ),
        encoding="utf-8",
    )
    r = _admit(
        root,
        _edit(card, "| write_scope | ** |", "| write_scope | src/auth/** |"),
    )
    assert r.returncode == 0
    card.write_text(
        card.read_text(encoding="utf-8").replace(
            "| write_scope | src/auth/** |", "| write_scope | ** |"
        ),
        encoding="utf-8",
    )
    r = _admit(root, _edit(card, "| state | SUBMITTED |", "| state | PLANNED |"))
    assert r.returncode == 2
    assert "card.owner_only_state" in r.stderr


# ── step 5: write_scope of a RUNNING card ────────────────────────────────────


def test_admit_write_in_running_scope_allows(tmp_path):
    root = _repo(tmp_path)
    _card(root, scope="src/auth/**")
    r = _admit(root, _write(root / "src/auth/token.py"))
    assert r.returncode == 0


def test_admit_no_card_denied(tmp_path):
    root = _repo(tmp_path)
    r = _admit(root, _write(root / "src/api/x.go"))
    assert r.returncode == 2
    assert "write.needs_running_card" in r.stderr
    assert "нет карточки в RUNNING" in r.stderr


def test_admit_planned_card_denied(tmp_path):
    """A PLANNED card is not active: an unclear state is not active either
    (fail-closed) — «no card in RUNNING»."""
    root = _repo(tmp_path)
    _card(root, state="PLANNED")
    r = _admit(root, _write(root / "src/auth/token.py"))
    assert r.returncode == 2
    assert "нет карточки в RUNNING" in r.stderr


def test_admit_submitted_card_denied(tmp_path):
    """SUBMITTED allows nothing: work handed over — nobody writes until
    return to RUNNING."""
    root = _repo(tmp_path)
    _card(root, state="SUBMITTED")
    r = _admit(root, _write(root / "src/auth/token.py"))
    assert r.returncode == 2
    assert "write.needs_running_card" in r.stderr


def test_admit_empty_write_scope_denied(tmp_path):
    """An empty write_scope covers nothing — fail-closed."""
    root = _repo(tmp_path)
    _card(root, scope="")
    r = _admit(root, _write(root / "src/auth/token.py"))
    assert r.returncode == 2
    assert "write.needs_running_card" in r.stderr


def test_admit_outside_scope_denied_and_lists_scopes(tmp_path):
    """A write outside the scopes of active cards: the stderr lists the
    globs of RUNNING cards."""
    root = _repo(tmp_path)
    _card(root, scope="src/auth/**, docs/api/**")
    r = _admit(root, _write(root / "web/app.py"))
    assert r.returncode == 2
    assert "write.needs_running_card" in r.stderr
    assert "src/auth/**" in r.stderr
    assert "docs/api/**" in r.stderr


def test_admit_scope_glob_semantics(tmp_path):
    """Globs §6.2: `src/auth` ≡ `src/auth/**` (subtree), `*` does not cross
    `/`, `**` — including zero segments; the list is separated by `;` too."""
    root = _repo(tmp_path)
    _card(root, scope="src/auth; src/*/main.go; src/**/gen.go")
    cases = [
        ("src/auth/token.py", 0),      # subtree without a wildcard
        ("src/authy/token.py", 2),     # a subtree is not a prefix
        ("src/api/main.go", 0),        # `*` — one segment
        ("src/api/v2/main.go", 2),     # `*` does not cross `/`
        ("src/gen.go", 0),             # `**` — zero segments
        ("src/a/b/gen.go", 0),         # `**` — many segments
    ]
    for rel, expected in cases:
        r = _admit(root, _write(root / rel))
        assert r.returncode == expected, rel


# ── stderr and root of the repo ──────────────────────────────────────────────


def test_admit_stderr_four_lines(tmp_path):
    """Rejection — exactly four lines of stderr §8."""
    root = _repo(tmp_path)
    _card(root, scope="src/auth/**")
    r = _admit(root, _write(root / "web/app.py"))
    assert r.returncode == 2
    lines = r.stderr.splitlines()
    assert len(lines) == 4
    assert lines[0].startswith("conduct: DENY [write.needs_running_card] ")
    assert lines[1].startswith("область: ")
    assert "src/auth/**" in lines[1]
    assert lines[2].startswith("исправление: ")
    assert lines[2].strip() != "исправление:"
    assert lines[3].startswith(
        "инцидент: запиши в карточку (scope_violations): write.needs_running_card "
    )


def test_admit_root_from_script_location(tmp_path):
    """The root is the directory above .scaffold/ where the script lies,
    not the session cwd: with cwd in a subdirectory a relative file_path
    resolves against the root, an absolute one — as is."""
    root = _repo(tmp_path)
    _card(root, scope="src/auth/**")
    sub = root / "docs" / "tasks"
    relative = {
        "tool_name": "Write",
        "tool_input": {"file_path": "src/auth/x.py", "content": "x\n"},
    }
    r = _admit(root, relative, cwd=sub)
    assert r.returncode == 0
    r = _admit(root, _write(root / "src/auth/y.py"), cwd=sub)
    assert r.returncode == 0
    # A relative path resolving through the call's cwd into the deny zone:
    # the relative case above passes via the service zone and proves
    # nothing about resolution; ../.scaffold/x from cwd docs — exactly
    # deny zone. cwd comes from the call JSON, as the harness sends it.
    r = _admit(
        root,
        {
            "tool_name": "Write",
            "tool_input": {"file_path": "../.scaffold/x", "content": "x\n"},
            "cwd": str(root / "docs"),
        },
        cwd=root / "docs",
    )
    assert r.returncode == 2
    assert "write.deny_zone" in r.stderr
