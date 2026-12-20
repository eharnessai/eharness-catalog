"""Static checks for the Windows catalog installer (install.ps1).

PowerShell is not required on the test machine, so the installer is NOT
executed here; these tests pin the contract that install.ps1 must match
install.sh on: plugin fallback, generic plugin iteration, the new
kilo_paths.py location and no stale tools/ path.
"""
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[3]


def ps1_text():
    return (CATALOG / "install.ps1").read_text(encoding="utf-8")


def test_no_stale_kilo_helper_path():
    text = ps1_text()
    assert "tools\\kilo_paths.py" not in text
    assert "tools/kilo_paths.py" not in text


def test_new_kilo_helper_path_present():
    assert "plugins\\scaffold\\scripts\\kilo_paths.py" in ps1_text()


def test_plugin_fallback_present():
    text = ps1_text()
    assert "plugins\\$Name\\skills\\$Name" in text


def test_generic_plugins_iteration_no_hardcoded_name():
    text = ps1_text()
    assert (text.count("superpowers")
            == text.count("superpowers@claude-plugins-official"))
    assert "plugins\\superpowers" not in text
    assert 'Join-Path $Here "plugins"' in text


def test_explicit_missing_skill_fails():
    text = ps1_text()
    assert "$Strict" in text


def test_home_not_hardcoded_to_userprofile_only():
    text = ps1_text()
    assert "$env:USERPROFILE" in text
    assert "$env:HOME" in text


def test_no_backslash_quote_escapes():
    # PowerShell escapes with the backtick; \" is not a valid escape inside a
    # double-quoted string and silently mangles the printed hint
    assert '\\"' not in ps1_text()


def test_plugins_directory_absence_guarded():
    # a missing plugins\ dir must not crash under
    # $ErrorActionPreference = "Stop": each plugins iteration needs a Test-Path
    # guard before it
    lines = ps1_text().splitlines()
    for i, line in enumerate(lines):
        if "Get-ChildItem -Directory $pluginsDir" in line:
            window = "\n".join(lines[max(0, i - 6):i])
            assert "Test-Path $pluginsDir" in window, line
    assert "Get-ChildItem -Directory (Join-Path $Here \"plugins\")" not in ps1_text()


def test_readme_notes_ps1_reviewed_statically_only():
    # install.ps1 has never run in a real Windows session (no PowerShell on
    # the dev machine); the README must say so next to the usage it presents,
    # so the disclaimer is not silently dropped later.
    readme = (CATALOG / "README.md").read_text(encoding="utf-8")
    assert "install.ps1 проверен только статически" in readme
    assert "в реальной Windows-сессии не запускался" in readme
