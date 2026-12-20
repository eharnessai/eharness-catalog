"""The plugin installer links the scaffold skill for each non-claude runtime.

Also covers the catalog-level root installer (../../install.sh): the generic
skill loop must cover both skills/ and plugins/<name>/skills/<name>.

Always runs with HOME pointed at a temp dir: neither installer must ever
touch the real user's ~/.config, ~/.claude or ~/.agents while tests run.
`claude plugin ...` is never executed here: plugin installation is asserted
statically (see test_root_installer_generic_plugins_loop).
"""
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CATALOG = Path(__file__).resolve().parents[3]


def run_installer(script, args, home):
    env = {**os.environ, "HOME": str(home)}
    return subprocess.run(
        ["bash", str(script)] + list(args),
        env=env, capture_output=True, text=True)


# --- plugin installer (plugins/scaffold/install.sh) -----------------------

@pytest.mark.parametrize("rt,rel", [
    ("opencode", ".config/opencode/skill/scaffold"),
    ("kilo", ".agents/skills/scaffold"),
    ("dsh", ".agents/skills/scaffold"),
])
def test_plugin_installer_links_skill(tmp_path, rt, rel):
    home = tmp_path / "home"
    home.mkdir()
    r = run_installer(ROOT / "install.sh", ["--runtime", rt], home)
    assert r.returncode == 0, r.stderr
    assert (home / rel / "SKILL.md").is_file()


# --- catalog installer (root install.sh), --copy so no symlink semantics --

def test_root_installer_ordinary_skill(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = run_installer(CATALOG / "install.sh",
                      ["--copy", "--skills", "record-skill"], home)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (home / ".claude" / "skills" / "record-skill" / "SKILL.md").is_file()


def test_root_installer_plugin_fallback_claude(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = run_installer(CATALOG / "install.sh",
                      ["--copy", "--skills", "scaffold"], home)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (home / ".claude" / "skills" / "scaffold" / "SKILL.md").is_file()


def test_root_installer_plugin_fallback_opencode(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = run_installer(CATALOG / "install.sh",
                      ["--copy", "--runtime", "opencode", "--skills", "scaffold"],
                      home)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (home / ".config" / "opencode" / "skill" / "scaffold" / "SKILL.md").is_file()


def test_root_installer_all_includes_plugin_skill(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = run_installer(CATALOG / "install.sh", ["--copy"], home)
    assert r.returncode == 0, r.stdout + r.stderr
    skills = home / ".claude" / "skills"
    assert (skills / "record-skill" / "SKILL.md").is_file()
    assert (skills / "scaffold" / "SKILL.md").is_file()
    # superpowers has no skill named superpowers: nothing to link
    assert not (skills / "superpowers").exists()


def test_root_installer_unknown_skill_fails(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = run_installer(CATALOG / "install.sh",
                      ["--copy", "--skills", "no-such-skill"], home)
    assert r.returncode != 0
    assert "no SKILL.md" in r.stdout


def test_root_installer_idempotent_rerun_skips(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    assert run_installer(
        CATALOG / "install.sh", ["--copy", "--skills", "record-skill"],
        home).returncode == 0
    # rerun: message as documented; an explicitly requested skill that must
    # be skipped is a failure (strict), while the generic loop stays green
    r = run_installer(CATALOG / "install.sh",
                      ["--copy", "--skills", "record-skill"], home)
    assert r.returncode != 0
    assert "exists (use --force to replace)" in r.stdout
    home2 = tmp_path / "home2"
    home2.mkdir()
    assert run_installer(CATALOG / "install.sh", ["--copy"], home2).returncode == 0
    r2 = run_installer(CATALOG / "install.sh", ["--copy"], home2)
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert "exists (use --force to replace)" in r2.stdout


def test_root_installer_kilo_jsonc_not_strict_json_warns(tmp_path):
    home = tmp_path / "home"
    (home / ".config" / "kilo").mkdir(parents=True)
    cfg = home / ".config" / "kilo" / "kilo.jsonc"
    cfg.write_text("// human comment, not strict JSON\n{}\n", encoding="utf-8")
    before = cfg.read_bytes()
    r = run_installer(CATALOG / "install.sh",
                      ["--copy", "--runtime", "opencode", "--skills", "record-skill"],
                      home)
    # exit 3 from kilo_paths.py is a warning + hint, not a crash
    assert r.returncode == 0, r.stdout + r.stderr
    assert "not rewriting" in r.stdout
    assert "kilo.jsonc" in r.stdout
    assert cfg.read_bytes() == before


def test_root_installer_generic_plugins_loop():
    """--with-plugins is asserted statically only; never executed in tests."""
    text = (CATALOG / "install.sh").read_text(encoding="utf-8")
    assert 'for pdir in "${HERE}"/plugins/*/' in text
    # generic: no hardcoded plugin name in the logic
    for line in text.splitlines():
        if "superpowers" in line:
            assert ("claude-plugins-official" in line
                    or line.lstrip().startswith("#")), line
    assert "plugins/superpowers" not in text
    # kilo helper at the new location
    assert "plugins/scaffold/scripts/kilo_paths.py" in text
    assert "tools/kilo_paths.py" not in text
