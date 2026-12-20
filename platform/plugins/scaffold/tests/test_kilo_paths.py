#!/usr/bin/env python3
"""Tests for scripts/kilo_paths.py — run: python3 tests/test_kilo_paths.py"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
HELPER = os.path.join(os.path.dirname(HERE), "scripts", "kilo_paths.py")

STRICT = {
    "provider": {"name": "p"},
    "skills": {"paths": ["C:\\\\Work\\\\git\\\\x"]},
    "mcp": {"codegraph": {"enabled": True}},
}
WIN_PATH = "C:\\Users\\a.gavrilov\\.config\\opencode\\skill"
POSIX_PATH = "/home/user/.config/opencode/skill"


class KiloPathsTests(unittest.TestCase):
    def run_helper(self, config, path):
        return subprocess.run(
            [sys.executable, HELPER, "add", path, "--config", config],
            capture_output=True, text=True)

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="kilo-paths-test-")

    def cfg(self, name):
        return os.path.join(self.dir, name)

    # --- strict JSON: edits ---

    def test_adds_posix_path_to_strict_json(self):
        c = self.cfg("c1.jsonc")
        with open(c, "w", encoding="utf-8") as f:
            json.dump({"skills": {"paths": []}}, f)
        r = self.run_helper(c, POSIX_PATH)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.load(open(c, encoding="utf-8"))
        self.assertEqual(data["skills"]["paths"], [POSIX_PATH])

    def test_adds_windows_path_with_correct_escaping(self):
        # raw file must contain doubled backslashes (valid JSON escape)
        c = self.cfg("c2.jsonc")
        with open(c, "w", encoding="utf-8") as f:
            json.dump({"skills": {"paths": []}}, f)
        r = self.run_helper(c, WIN_PATH)
        self.assertEqual(r.returncode, 0, r.stderr)
        raw = open(c, encoding="utf-8").read()
        self.assertIn("\\\\Users\\\\a.gavrilov\\\\.config\\\\opencode\\\\skill", raw)
        self.assertEqual(json.load(open(c, encoding="utf-8"))["skills"]["paths"], [WIN_PATH])

    def test_already_present_leaves_file_byte_identical(self):
        c = self.cfg("c3.jsonc")
        with open(c, "w", encoding="utf-8") as f:
            json.dump({"skills": {"paths": [WIN_PATH]}}, f, indent=2)
        before = open(c, "rb").read()
        r = self.run_helper(c, WIN_PATH)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already", r.stdout.lower())
        self.assertEqual(open(c, "rb").read(), before)

    def test_duplicate_check_ignores_separator_style(self):
        # stored with forward slashes, requested with backslashes = same dir
        c = self.cfg("c4.jsonc")
        with open(c, "w", encoding="utf-8") as f:
            json.dump({"skills": {"paths": [WIN_PATH.replace("\\", "/")]}}, f)
        r = self.run_helper(c, WIN_PATH)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already", r.stdout.lower())
        data = json.load(open(c, encoding="utf-8"))
        self.assertEqual(len(data["skills"]["paths"]), 1)

    def test_creates_skills_section_when_absent(self):
        c = self.cfg("c5.jsonc")
        with open(c, "w", encoding="utf-8") as f:
            json.dump({"provider": {"name": "p"}}, f)
        r = self.run_helper(c, POSIX_PATH)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.load(open(c, encoding="utf-8"))
        self.assertEqual(data["skills"]["paths"], [POSIX_PATH])
        self.assertEqual(data["provider"], {"name": "p"})

    def test_preserves_other_keys_and_order(self):
        c = self.cfg("c6.jsonc")
        with open(c, "w", encoding="utf-8") as f:
            json.dump({"provider": {}, "skills": {"paths": []}, "mcp": {}}, f)
        r = self.run_helper(c, POSIX_PATH)
        self.assertEqual(r.returncode, 0, r.stderr)
        raw = open(c, encoding="utf-8").read()
        self.assertLess(raw.index('"provider"'), raw.index('"skills"'))
        self.assertLess(raw.index('"skills"'), raw.index('"mcp"'))

    # --- strict JSON: file shape ---

    def test_crlf_preserved(self):
        c = self.cfg("c7.jsonc")
        with open(c, "w", encoding="utf-8", newline="") as f:
            f.write(json.dumps({"skills": {"paths": []}}, indent=2).replace("\n", "\r\n"))
        r = self.run_helper(c, POSIX_PATH)
        self.assertEqual(r.returncode, 0, r.stderr)
        raw = open(c, "rb").read().decode("utf-8")
        self.assertNotIn("}\r\n{\r\n", raw.replace("\r\n\r\n", "}\r\n{"))  # no mixed LF-only lines
        self.assertTrue(all(line.endswith("\r") for line in raw.split("\n")[:-1]))

    def test_output_has_no_bom(self):
        c = self.cfg("c8.jsonc")
        with open(c, "w", encoding="utf-8") as f:
            json.dump({"skills": {"paths": []}}, f)
        self.run_helper(c, POSIX_PATH)
        raw = open(c, "rb").read()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))

    def test_non_ascii_survives(self):
        c = self.cfg("c9.jsonc")
        with open(c, "w", encoding="utf-8") as f:
            json.dump({"provider": {"name": "провайдер"}, "skills": {"paths": []}}, f,
                      ensure_ascii=False, indent=2)
        r = self.run_helper(c, POSIX_PATH)
        self.assertEqual(r.returncode, 0, r.stderr)
        raw = open(c, encoding="utf-8").read()
        self.assertIn("провайдер", raw)

    # --- not strict JSON: never rewrite ---

    def test_jsonc_with_comments_left_alone(self):
        c = self.cfg("d1.jsonc")
        body = '{\n  // my comment\n  "skills": { "paths": [] }\n}\n'
        with open(c, "w", encoding="utf-8") as f:
            f.write(body)
        before = open(c, "rb").read()
        r = self.run_helper(c, POSIX_PATH)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(open(c, "rb").read(), before)
        self.assertIn("manually", r.stdout.lower())
        self.assertIn(POSIX_PATH, r.stdout)

    def test_trailing_comma_left_alone(self):
        c = self.cfg("d2.jsonc")
        body = '{\n  "skills": { "paths": [] },\n}\n'
        with open(c, "w", encoding="utf-8") as f:
            f.write(body)
        before = open(c, "rb").read()
        r = self.run_helper(c, POSIX_PATH)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(open(c, "rb").read(), before)

    # --- unexpected shape: never rewrite ---

    def test_paths_not_a_list_left_alone(self):
        c = self.cfg("d3.jsonc")
        body = '{"skills": {"paths": "oops"}}'
        with open(c, "w", encoding="utf-8") as f:
            f.write(body)
        before = open(c, "rb").read()
        r = self.run_helper(c, POSIX_PATH)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(open(c, "rb").read(), before)
        self.assertIn("manually", r.stdout.lower())

    def test_top_level_not_object_left_alone(self):
        c = self.cfg("d4.jsonc")
        with open(c, "w", encoding="utf-8") as f:
            f.write("[]")
        before = open(c, "rb").read()
        r = self.run_helper(c, POSIX_PATH)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(open(c, "rb").read(), before)

    # --- missing file ---

    def test_missing_file_prints_hint_creates_nothing(self):
        c = self.cfg("absent.jsonc")
        r = self.run_helper(c, POSIX_PATH)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(c))
        self.assertIn(POSIX_PATH, r.stdout)


# --- pytest-style: moved-plugin behaviour (see task-2 brief) ---

import pathlib

_SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
import kilo_paths  # noqa: E402


def test_add_is_idempotent(tmp_path):
    cfg = tmp_path / "kilo.jsonc"
    cfg.write_text('{"skills": {"paths": []}}', encoding="utf-8")
    for _ in range(2):
        assert kilo_paths.main(["add", "/x/skills", "--config", str(cfg)]) == 0
    assert json.loads(cfg.read_text(encoding="utf-8"))["skills"]["paths"] == ["/x/skills"]


def test_foreign_fields_kept(tmp_path):
    cfg = tmp_path / "kilo.jsonc"
    cfg.write_text('{"theme": "dark", "skills": {"paths": []}}', encoding="utf-8")
    kilo_paths.main(["add", "/x/skills", "--config", str(cfg)])
    assert json.loads(cfg.read_text(encoding="utf-8"))["theme"] == "dark"


def test_jsonc_refused_loudly_and_left_byte_identical(tmp_path, capsys):
    cfg = tmp_path / "kilo.jsonc"
    raw = '{\n  // comment\n  "skills": {"paths": []}\n}\n'
    cfg.write_text(raw, encoding="utf-8")
    assert kilo_paths.main(["add", "/x/skills", "--config", str(cfg)]) == 3
    assert cfg.read_text(encoding="utf-8") == raw
    out = capsys.readouterr().out
    assert "not strict JSON" in out and "/x/skills" in out


def test_write_leaves_no_temp_file(tmp_path):
    cfg = tmp_path / "kilo.jsonc"
    cfg.write_text('{"skills": {"paths": []}}', encoding="utf-8")
    kilo_paths.main(["add", "/x/skills", "--config", str(cfg)])
    assert [p.name for p in tmp_path.iterdir()] == ["kilo.jsonc"]


@pytest.mark.skipif(os.geteuid() == 0,
                    reason="root ignores permission bits; chmod semantics differ")
def test_rewrite_preserves_existing_config_mode(tmp_path):
    # The atomic rewrite (mkstemp + os.replace) must not silently drop the
    # config's permission bits: an existing 0644 kilo.jsonc stays 0644.
    cfg = tmp_path / "kilo.jsonc"
    cfg.write_text('{"skills": {"paths": []}}', encoding="utf-8")
    os.chmod(cfg, 0o644)
    assert kilo_paths.main(["add", "/x/skills", "--config", str(cfg)]) == 0
    assert stat.S_IMODE(os.stat(cfg).st_mode) == 0o644


if __name__ == "__main__":
    unittest.main()
