"""Repo scanner heuristics for the scaffold adapter (draft observations).

`scan_repo` walks a repository and returns a *draft* of observations: raw,
provenance-backed facts (language markers, package managers, build commands,
services, existing conventions). It never makes decisions -- turning the draft
into a scaffold profile is the agent's job, confirmed by the human gate.

Precise semantics (what is returned when facts are partially absent):

- The returned dict ALWAYS contains every section key: ``stack``,
  ``package_managers``, ``commands``, ``services``, ``conventions``. Each
  section is a list, empty when nothing was found. An empty section is a
  finding ("marker not found"), not an error and not a missing key.
- Absence is absence: a missing or unreadable marker file yields no fact for
  it and never raises. Read errors are collected in the ``errors`` section
  (observations about failures, still not facts).
- Every fact carries evidence relative to the repo root: either ``path`` or
  ``path:line``, so the agent and the human gate can verify it.
- Walking is bounded (pruned dirs, depth and file-count caps) so huge or
  non-standard trees cannot hang the scan.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

# Marker file -> language label.
LANGUAGE_MARKERS = (
    ("go.mod", "go"),
    ("pyproject.toml", "python"),
    ("package.json", "javascript"),
    ("Cargo.toml", "rust"),
    ("Gemfile", "ruby"),
)

# Lockfile / manifest -> package manager label.
PACKAGE_MANAGER_MARKERS = (
    ("uv.lock", "uv"),
    ("poetry.lock", "poetry"),
    ("package-lock.json", "npm"),
    ("go.sum", "go modules"),
)

# Recipe targets that map to profile commands (only these are reported).
COMMAND_NAMES = ("build", "test", "lint")

COMPOSE_FILENAMES = (
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yml",
    "compose.yaml",
)

CONVENTION_FILES = ("AGENTS.md", "CLAUDE.md", "docs/wiki/_index.md", ".env.example")

ADR_DIR = "docs/wiki/decisions"
ADR_GLOB = "adr-*.md"
CONTRACTS_DIR = "docs/wiki/contracts"

PRUNED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "vendor",
    "__pycache__",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    "dist",
    "target",
    ".idea",
    ".vscode",
}

MAX_DEPTH = 8
MAX_FILES_WALKED = 20_000
MAX_SERVICES = 50

# Makefile / justfile recipe line: a name token, optional args, then ':'.
# Negative lookaheads skip variable assignments (`VAR := x`, `VAR ?= x`)
# and pattern rules (`%.o:`).
_RECIPE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.-]*)((?:[ \t][^:#=]*?)?)\s*:(?![=!@])")


def scan_repo(repo_path: str) -> dict:
    """Return a draft of observations about a repository (never raises).

    See the module docstring for the exact semantics of absent facts. A
    non-existent or unreadable repo yields a draft with all sections empty
    and an entry in ``errors`` -- never an exception.
    """
    draft: dict = {
        "repo_path": str(repo_path),
        "stack": [],
        "package_managers": [],
        "commands": [],
        "services": [],
        "conventions": [],
        "errors": [],
    }
    root = Path(repo_path)
    if not root.is_dir():
        draft["errors"].append({"path": str(repo_path), "reason": "not a directory"})
        return draft

    _scan_root_markers(root, draft)
    _scan_conventions(root, draft)
    _scan_tree(root, draft)
    return draft


# ── Root-level marker files ──────────────────────────────────────────────────


def _scan_root_markers(root: Path, draft: dict) -> None:
    for filename, language in LANGUAGE_MARKERS:
        if _is_file(root / filename):
            draft["stack"].append({"language": language, "evidence": filename})
    for filename, manager in PACKAGE_MANAGER_MARKERS:
        if _is_file(root / filename):
            draft["package_managers"].append({"name": manager, "evidence": filename})
    for recipe_file in ("Makefile", "justfile"):
        _scan_recipes(root / recipe_file, recipe_file, draft)


def _scan_recipes(path: Path, rel_path: str, draft: dict) -> None:
    """Record build/test/lint recipe targets with line provenance."""
    if not _is_file(path):
        return
    for lineno, line in _read_lines(path, rel_path, draft):
        match = _RECIPE_RE.match(line)
        if not match:
            continue
        target = match.group(1)
        if target.startswith(".") or "%" in target:
            continue
        if target.lower() in COMMAND_NAMES:
            draft["commands"].append(
                {
                    "command": target.lower(),
                    "target": target,
                    "evidence": f"{path.name}:{lineno}",
                }
            )


# ── Existing conventions ─────────────────────────────────────────────────────


def _scan_conventions(root: Path, draft: dict) -> None:
    for rel in CONVENTION_FILES:
        if _is_file(root / rel):
            draft["conventions"].append({"kind": "file", "name": rel, "evidence": rel})

    adr_dir = root / ADR_DIR
    try:
        adr_files = sorted(p.name for p in adr_dir.glob(ADR_GLOB)) if adr_dir.is_dir() else []
    except OSError:
        adr_files = []
    if adr_files:
        draft["conventions"].append(
            {
                "kind": "adr",
                "pattern": ADR_GLOB,
                "count": len(adr_files),
                "evidence": f"{ADR_DIR}/{adr_files[0]}",
            }
        )

    contracts_dir = root / CONTRACTS_DIR
    if contracts_dir.is_dir():
        try:
            count = sum(1 for p in contracts_dir.iterdir() if p.is_file())
        except OSError:
            count = 0
        if count:
            draft["conventions"].append(
                {"kind": "contracts-dir", "count": count, "evidence": CONTRACTS_DIR}
            )


# ── Tree walk: compose services, Dockerfiles, service entry points ───────────


def _scan_tree(root: Path, draft: dict) -> None:
    files_seen = 0
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1
        if depth >= MAX_DEPTH:
            dirnames[:] = []
        dirnames[:] = sorted(d for d in dirnames if d not in PRUNED_DIRS)

        # ASCII sort is load-bearing for dedup: "Dockerfile"/"docker-compose*"
        # sort before "main.go", so the compose/Dockerfile fact is registered
        # before the entry-heuristic check runs. A different sort key
        # (e.g. key=str.lower) puts "main.go" first and reintroduces duplicates.
        for filename in sorted(filenames):
            files_seen += 1
            if files_seen > MAX_FILES_WALKED:
                draft["errors"].append(
                    {
                        "path": rel_dir.replace(os.sep, "/"),
                        "reason": f"file cap {MAX_FILES_WALKED} reached, walk stopped",
                    }
                )
                return
            rel_path = filename if rel_dir == "." else f"{rel_dir}{os.sep}{filename}"
            rel_path = rel_path.replace(os.sep, "/")

            if filename in COMPOSE_FILENAMES:
                _scan_compose(Path(dirpath) / filename, rel_path, draft)
            elif filename == "Dockerfile":
                _add_service(draft, name=_service_label(rel_path), source="dockerfile",
                             evidence=rel_path)
            elif filename == "main.py" and rel_dir != ".":
                _add_service(draft, name=rel_dir.replace(os.sep, "/"), source="main-py",
                             evidence=rel_path)
            elif _is_cmd_main_go(rel_path):
                parts = rel_path.split("/")
                _add_service(draft, name=f"cmd/{parts[1]}", source="go-cmd", evidence=rel_path)
            elif _is_entry_heuristic_main_go(rel_path):
                parts = rel_path.split("/")
                name = f"{parts[0]}/{parts[1]}"
                # Dedup: the same dir may already be known from compose/Dockerfile.
                if not any(fact["name"] == name for fact in draft["services"]):
                    _add_service(draft, name=name, source="entry-heuristic", evidence=rel_path)


def _is_cmd_main_go(rel_path: str) -> bool:
    parts = rel_path.split("/")
    return len(parts) == 3 and parts[0] == "cmd" and parts[2] == "main.go"


def _is_entry_heuristic_main_go(rel_path: str) -> bool:
    """Go entry point under ``app/`` or ``services/`` compose/Dockerfile missed.

    A heuristic: it can be noisy on script-heavy repos (the MAX_SERVICES cap
    bounds how much noise it can produce).
    """
    parts = rel_path.split("/")
    return len(parts) == 3 and parts[0] in ("app", "services") and parts[2] == "main.go"


def _service_label(rel_path: str) -> str:
    """Human-readable service name for a Dockerfile: parent dir, "(root)" at top."""
    parent = rel_path.rsplit("/", 1)[0] if "/" in rel_path else "."
    return "(root)" if parent == "." else parent


def _add_service(draft: dict, name: str, source: str, evidence: str) -> None:
    if len(draft["services"]) >= MAX_SERVICES:
        return
    draft["services"].append({"name": name, "source": source, "evidence": evidence})


def _scan_compose(path: Path, rel_path: str, draft: dict) -> None:
    """Extract top-level ``services:`` entries with line provenance (no YAML dep)."""
    in_services = False
    for lineno, line in _read_lines(path, rel_path, draft):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not in_services:
            if line.rstrip().endswith(":") and stripped.split(":")[0].strip() == "services":
                in_services = True
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            in_services = False
            continue
        if indent == 2 and line.rstrip().endswith(":"):
            name = stripped[:-1].strip().strip("\"'")
            _add_service(draft, name=name, source="docker-compose",
                         evidence=f"{rel_path}:{lineno}")


# ── Safe read helpers ────────────────────────────────────────────────────────


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def _read_lines(path: Path, rel_path: str, draft: dict):
    """Yield (lineno, line) for a text file.

    A missing file is silent absence (no fact, no error); any other read
    failure is recorded in ``errors`` (repo-relative path) and yields nothing.
    """
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for lineno, line in enumerate(f, 1):
                yield lineno, line.rstrip("\n")
    except FileNotFoundError:
        return
    except OSError as exc:
        draft["errors"].append({"path": rel_path, "reason": str(exc)})
