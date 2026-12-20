"""Regression baseline (conduct Task 6): a profile WITHOUT ``conduct``
renders as 0.4.1 rendered it (plan Global Constraint / spec §13).

Baseline fixture ``tests/fixtures/conduct-baseline-041/``: the raw render
of the two no-conduct profiles produced ONCE by the committed 0.4.1 code
(``git archive 44cb19c`` into a temp directory — never by stash/checkout;
see the fixture README for the exact command and profiles). The fresh
render of the same profiles with the current code must equal it after
exactly the sanctioned differences:

- the version inside every marker line (``v0.4.1`` → ``v0.5.0``) — every
  file;
- the removed never-matching ``Write(./…/**)`` deny entries — ONLY in the
  zone profile's claude-code snippet (Task 3, fact check 3);
- in the generated check script, what Tasks 4–5 baked in (the ``--admit``
  mode, the conduct audit and the new constants) — pinned hunk-by-hunk in
  :func:`test_check_script_delta_is_conduct_only`: every baseline line the
  fresh script loses must be one of the conduct-caused rewraps, and
  nothing else may disappear.

Any other difference fails these tests — the normalisations here must be
widened only by a new sanctioned, documented difference, never to make a
surprising diff pass.
"""

import difflib
import re
from pathlib import Path

from conftest import _minimal_profile_dict, _with_machine_deny
from generators.enforce import render_check_script
from generators.paths import CHECK_SCRIPT_NAME
from generators.render import TEMPLATE_VERSION, render_all

BASELINE = Path(__file__).resolve().parent / "fixtures" / "conduct-baseline-041"
OLD_VERSION = "0.4.1"

# The stack.commands of the zone profile — the same dict
# test_enforce_snippets.py renders snippets from (commands resolvable
# anywhere, so the snippet content is machine-independent).
SNIPPET_COMMANDS = {
    "build": "python3 --version",
    "test": "make test",
    "lint": "python3 -m py_compile svc/api/main.py",
}

CC_SNIPPET = ".scaffold/harness/claude-code.md"

# The never-matching deny entries: always emitted after an Edit entry in
# the same JSON list, so removing ``, "Write(...)"`` is exactly Task 3's
# change (spec §13: «теряет элементы Write(./…/**)»).
_WRITE_DENY_ENTRY = re.compile(r', "Write\([^"]*\)"')


def _as_current_version(text: str) -> str:
    """The one sanctioned textual difference in every file: the version
    inside the marker line (spec §13: байт-в-байт, кроме версии в маркере)."""
    return text.replace(f"v{OLD_VERSION}", f"v{TEMPLATE_VERSION}")


def _drop_write_deny(text: str) -> str:
    return _WRITE_DENY_ENTRY.sub("", text)


def _profiles() -> dict[str, dict]:
    """The two baseline profiles, both WITHOUT ``conduct`` in targets:
    the minimal profile dict of conftest, and the same with a machine_deny
    zone, claude-code and the snippet-test commands."""
    zones = _with_machine_deny(_minimal_profile_dict(), "vendor")
    zones["harnesses"] = ["claude-code"]
    zones["stack"] = {**zones["stack"], "commands": dict(SNIPPET_COMMANDS)}
    return {"minimal": _minimal_profile_dict(), "zones": zones}


def _fresh_render(profile: dict) -> dict[str, str]:
    """The same render the init orchestration holds: render_all + the check
    script under CHECK_SCRIPT_NAME."""
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    rendered[CHECK_SCRIPT_NAME] = render_check_script(TEMPLATE_VERSION)
    return rendered


def _baseline_files(name: str) -> dict[str, str]:
    root = BASELINE / name
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_profile_without_conduct_renders_as_0_4_1():
    """Every rendered file of a no-conduct profile equals the 0.4.1
    baseline after the marker-version normalisation — except the zone
    profile's claude-code snippet, which differs exactly by the removed
    Write entries. Same file set, no conduct files, no surprises."""
    for name, profile in _profiles().items():
        baseline = _baseline_files(name)
        fresh = _fresh_render(profile)
        assert set(fresh) == set(baseline), name
        assert not any("conduct" in path for path in fresh), name
        for rel, old_text in baseline.items():
            if rel == CHECK_SCRIPT_NAME:
                # The script's sanctioned delta (the --admit mode, the audit
                # and the constants of Tasks 4–5) is pinned line-by-line in
                # test_check_script_delta_is_conduct_only — not re-checked
                # here.
                continue
            expected = _as_current_version(old_text)
            if name == "zones" and rel == CC_SNIPPET:
                expected = _drop_write_deny(expected)
            assert fresh[rel] == expected, (name, rel)


def test_zone_snippet_change_is_exactly_write_removal():
    """The positive half of the snippet delta: the fresh claude-code
    snippet really lost the Write entries (the profile has a machine_deny
    zone, so the fragment renders) and keeps the Edit entry."""
    fresh = _fresh_render(_profiles()["zones"])[CC_SNIPPET]
    assert '"deny": ["Edit(./vendor/**)"]' in fresh
    assert "Write(" not in fresh


# Baseline lines the fresh check script legitimately loses (beyond the
# marker line, which _as_current_version covers) — each conduct-caused,
# none behavioural:
# - the module docstring rewrapped by the new items 6 (--admit) and 7
#   (check_conduct) of spec §9, and by the --admit exit-code sentence;
# - the SNIPPET_CAPABILITIES line: claude-code gains the conduct snippet
#   capabilities (stage_gates / kernel_verdict / subagent_scope);
# - the _check_repo_config docstring extended by the conduct-fragment
#   case, and `global snippets_compared` moved above the loop it guards.
SCRIPT_CONDUCT_REWRAPS = (
    "сравнением sha256 с манифестом. Проверяет пять вещей:",
    "   а не фактическое поведение харнесса.",
    "проваленная проверка напечатана человекочитаемой строкой).",
    'SNIPPET_CAPABILITIES = {"claude-code": ["path_deny", "stop_hook"], '
    '"opencode": ["path_deny", "lead_no_write"], "kilo": ["path_deny"], '
    '"dsh": ["stop_hook"]}',
    '    делают конфиг непарсимым). Сверяются только фрагменты сниппета."""',
    "            global snippets_compared",
)


def test_check_script_delta_is_conduct_only():
    """The fresh check script keeps every baseline line except the pinned
    conduct rewraps (and the marker version): Tasks 4–5 only ADDED the
    --admit mode, the audit and the constants — for a profile without
    conduct nothing else changed."""
    for name in _profiles():
        old_lines = _as_current_version(
            _baseline_files(name)[CHECK_SCRIPT_NAME]
        ).splitlines()
        new_lines = _fresh_render(_profiles()[name])[CHECK_SCRIPT_NAME].splitlines()
        matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
        removed: list[str] = []
        for tag, i1, i2, _j1, _j2 in matcher.get_opcodes():
            if tag in ("delete", "replace"):
                removed.extend(old_lines[i1:i2])
        assert removed == list(SCRIPT_CONDUCT_REWRAPS), name
