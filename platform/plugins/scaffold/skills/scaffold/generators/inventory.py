"""Inventory pass-through files (Task 13): the disk channel between
subagents.

Design 7.2: in ``lead-only`` mode the context-heavy steps run in a
no-write subagent whose return channel to the lead is an exit code plus
an artifact path on disk — never the full result printed into the
conversation. This module is that channel for the repo scan result and
the contracts inventory:

- :func:`dump_json` writes any result as deterministic JSON (sorted keys,
  indent 2, unicode kept) and returns ``{"path", "lines"}`` — the short
  summary the snippet prints instead of the full payload;
- :func:`discover_to_file` runs
  :func:`analyzers.contracts.discover` and writes the entries, returning
  ``{"path", "total", "summary_lines"}`` with at most 10 summary lines;
- :func:`load_inventory` reads the file back at the render step, which
  passes it as ``extra["contracts_inventory"]`` — the inventory travels
  from one subagent to the next through the disk, not through the lead.

Everything lands under ``.scaffold/tmp/`` in the client repo; SKILL.md
prescribes removing that directory after generation. Standard library
plus the existing ``discover`` only.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from analyzers.contracts import discover

INVENTORY_TMP_DIR = ".scaffold/tmp"
CONTRACTS_INVENTORY_NAME = "contracts-inventory.json"


def dump_json(data: Any, out_path: Path) -> dict[str, Any]:
    """Write ``data`` as deterministic JSON, creating parent directories.

    Deterministic: ``sort_keys=True`` and ``indent=2`` — two dumps of the
    same data are byte-identical, so the file can be diffed and hashed
    like any other artifact. Returns ``{"path": <absolute path str>,
    "lines": <number of lines written>}`` — the snippet prints only this,
    the payload stays on disk.
    """
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8")
    return {"path": str(path.absolute()), "lines": text.count("\n")}


def load_inventory(path: Path) -> list[dict]:
    """Read back what :func:`dump_json` / :func:`discover_to_file` wrote.

    A missing file raises ``FileNotFoundError`` — the render step must not
    silently render an empty contracts map because a subagent failed to
    write its artifact; loud failure, not a false ``contract_not_found``.
    """
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def discover_to_file(root: Path, out_path: Path,
                     extra_sources: list[dict] | None = None,
                     skip: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Run :func:`discover`, write the entries, return the short summary.

    Returns ``{"path", "total", "summary_lines"}`` — ``path`` is the
    written file (what the lead and the render step need), ``total`` the
    entry count, ``summary_lines`` at most 10 lines: the entry count, the
    distribution by ``kind`` and by ``parse_status``, and the number of
    entries carrying diagnostics. Entries without a key the summary
    counts are tallied under ``?`` instead of being dropped silently.
    """
    entries = discover(Path(root), extra_sources=extra_sources, skip=skip)
    dumped = dump_json(entries, Path(out_path))
    kinds = Counter(str(entry.get("kind", "?")) for entry in entries)
    statuses = Counter(str(entry.get("parse_status", "?")) for entry in entries)
    with_diagnostics = sum(1 for entry in entries if entry.get("diagnostics"))
    summary = [
        f"всего записей: {len(entries)}",
        "по kind: " + (", ".join(f"{k}: {v}" for k, v in sorted(kinds.items())) or "нет"),
        "по parse_status: "
        + (", ".join(f"{k}: {v}" for k, v in sorted(statuses.items())) or "нет"),
        f"записей с diagnostics: {with_diagnostics}",
    ]
    return {"path": dumped["path"], "total": len(entries), "summary_lines": summary}
