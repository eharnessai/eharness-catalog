#!/usr/bin/env python3
"""kilo_paths.py — add a skills directory to kilocode's kilo.jsonc.

Policy (safety first): only configs that parse as STRICT JSON are rewritten.
Anything else (JSONC comments, trailing commas, wrong shapes) is left
byte-identical, the manual snippet is printed and exit code 3 is returned —
no silent refusal. A missing config file is not a refusal: the snippet is
printed (exit 0) and nothing is created. A BOM on input is tolerated
(stripped on rewrite). Windows paths get correct JSON escaping automatically.
CRLF/LF style of the original file is preserved. Rewrites are atomic: the
new content is written to a temp file in the config's directory, then
os.replace()d into place, so a crash never leaves a half-written config.

Usage:
    python3 kilo_paths.py add <path> [--config <kilo.jsonc>]

Exit codes: 0 = added / already present / hint for a missing config;
3 = конфиг не переписан (не строгий JSON или другая форма) — напечатана ручная подсказка;
2 = usage error.
"""
import argparse
import json
import os
import stat
import sys
import tempfile

DEFAULT_CONFIG = os.path.join(
    os.path.expanduser("~"), ".config", "kilo", "kilo.jsonc")


def manual_snippet(path, config):
    quoted = path.replace("\\", "\\\\")
    return (
        'add manually to "%s" (section "skills"):\n'
        '    "skills": {\n      "paths": [\n        "%s"\n      ]\n    }'
        % (config, quoted)
    )


def same_dir(a, b):
    norm = lambda p: os.path.normcase(os.path.normpath(p)).replace("\\", "/").rstrip("/")
    return norm(a) == norm(b)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Add a skills path to kilo.jsonc.")
    ap.add_argument("cmd", choices=["add"], help="only 'add' is supported")
    ap.add_argument("path", help="skills directory to add")
    ap.add_argument("--config", default=DEFAULT_CONFIG,
                    help="kilo.jsonc path (default: %(default)s)")
    args = ap.parse_args(argv)
    path, config = args.path, args.config

    if not os.path.isfile(config):
        print("kilo.jsonc not found at %s" % config)
        print("create it with:")
        print(manual_snippet(path, config))
        return 0

    with open(config, "rb") as f:
        raw_bytes = f.read()
    crlf = b"\r\n" in raw_bytes
    raw = raw_bytes.decode("utf-8-sig")

    def leave_alone(reason):
        print("not rewriting %s: %s" % (config, reason))
        print(manual_snippet(path, config))
        return 3

    try:
        data = json.loads(raw)
    except ValueError as e:
        return leave_alone("not strict JSON (%s)" % e)

    if not isinstance(data, dict):
        return leave_alone("top level is not an object")
    skills = data.get("skills")
    if skills is None:
        skills = data["skills"] = {}
    if not isinstance(skills, dict):
        return leave_alone('"skills" is not an object')
    paths = skills.get("paths")
    if paths is None:
        paths = skills["paths"] = []
    if not isinstance(paths, list):
        return leave_alone('"skills.paths" is not a list')

    for p in paths:
        if isinstance(p, str) and same_dir(p, path):
            print("already present in %s: %s" % (config, path))
            return 0

    paths.append(path)
    out = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if crlf:
        out = out.replace("\n", "\r\n")

    # Atomic rewrite: temp file in the config's own directory, then os.replace
    # onto the config path. No temp file survives, not even on a failed write.
    # mkstemp creates the temp file with mode 0600; os.replace would keep that
    # mode, silently locking an existing config (e.g. 0644) down — so the
    # existing permission bits are applied to the temp file first.
    existing_mode = stat.S_IMODE(os.stat(config).st_mode)
    fd, tmp = tempfile.mkstemp(
        dir=os.path.dirname(config) or ".", prefix=os.path.basename(config) + ".",
        suffix=".tmp")
    try:
        os.fchmod(fd, existing_mode)
        with os.fdopen(fd, "wb") as f:
            f.write(out.encode("utf-8"))
        os.replace(tmp, config)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    print("added %s -> %s" % (path, config))
    return 0


if __name__ == "__main__":
    sys.exit(main())
