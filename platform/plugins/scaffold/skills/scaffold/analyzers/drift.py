"""Drift detection (T17): profile.modules[].path vs the actual tree.

``detect_drift`` compares the module map (``profile.modules[].path``) with
what the repository actually contains and returns raw findings with
provenance -- never decisions. It NEVER edits the profile or any repo file:
turning a finding into a profile edit is the human's job (controller
ruling 1); the update report only carries the suggestions.

Algorithm (controller ruling 2):

- every ``modules[].path`` that is not a directory on disk is either MOVED
  (a candidate exists: a directory with a module marker whose basename is
  similar to the old one -- prefix/suffix containment or levenshtein <= 2,
  no third-party deps) or VANISHED (no candidate);
- directories with module markers outside the map (and outside occupied
  module paths) are NEW modules without a description.

Module markers are reused from :mod:`analyzers.scan` (go.mod, pyproject.toml,
package.json, ...). Every finding carries evidence relative to the repo root
in scan.py style (``path``): e.g. ``svc/api-v2/go.mod`` proves where the
moved module lives now. Walking is bounded by the same pruned dirs, depth
and file-count caps as ``scan_repo``.
"""

from __future__ import annotations

import os
from pathlib import Path

from analyzers.scan import LANGUAGE_MARKERS, MAX_DEPTH, MAX_FILES_WALKED, PRUNED_DIRS

# A directory containing any of these "looks like a module" (scan.py markers).
MODULE_MARKERS = tuple(name for name, _language in LANGUAGE_MARKERS)

# Controller ruling 2: "похожее имя" = prefix/suffix containment or
# levenshtein <= 2 -- a simple function, no dependencies.
MAX_MOVE_DISTANCE = 2

# Short basenames (< this) only ever compare equal: "go" prefix-matching
# half the tree is noise, not a move candidate.
NAME_MIN_LEN = 3


def detect_drift(root: str, profile: dict) -> dict:
    """Compare the profile module map with the tree. Never raises.

    Returns a draft with three sections (always present, each possibly
    empty -- an empty section is a finding "nothing drifted here", same
    semantics as ``scan_repo`` sections):

    - ``moved``:    [{"from": old, "to": new, "evidence": "new/<marker>"}]
    - ``vanished``: [{"path": old, "evidence": old}] -- no move candidate
    - ``new``:      [{"path": dir, "evidence": "dir/<marker>"}]

    Read-only: no profile or repo file is ever written.
    """
    drift: dict = {"moved": [], "vanished": [], "new": []}
    modules = [
        str(module.get("path", "")).strip("/")
        for module in (profile.get("modules") or [])
        if str(module.get("path", "")).strip()
    ]
    occupied = set(modules)
    try:
        markers, walk_truncated = _marker_dirs(root)
    except OSError:
        return drift  # unreadable tree: no findings, never an exception

    claimed: set[str] = set()
    for old in modules:
        if (Path(root) / old).is_dir():
            continue
        candidates = [
            directory
            for directory in sorted(markers)
            if _is_free(directory, occupied, claimed)
            and _similar(_basename(old), _basename(directory))
        ]
        if candidates:
            # Exactly one move suggestion per vanished module: the first
            # sorted candidate. Several similarly-named directories would
            # otherwise repeat the same "from" in several rows, and only
            # one of them can actually be the old home.
            candidate = candidates[0]
            claimed.add(candidate)
            drift["moved"].append({
                "from": old,
                "to": candidate,
                "evidence": f"{candidate}/{markers[candidate]}",
            })
        else:
            drift["vanished"].append({"path": old, "evidence": old})

    for directory in sorted(markers):
        # A nested marker inside an already-claimed move target is not a
        # new module either — claimed targets are occupied here just like
        # mapped module paths.
        if _is_free(directory, occupied, claimed) and not _nested(
            directory, occupied | claimed
        ):
            drift["new"].append({
                "path": directory,
                "evidence": f"{directory}/{markers[directory]}",
            })
    if walk_truncated:
        # The draft may be incomplete (same partial semantics as
        # scan_repo's walk stop) — say so instead of staying silent.
        drift["note"] = (
            f"обход дерева остановлен лимитом {MAX_FILES_WALKED} файлов — "
            "в дрейфе возможны пропуски"
        )
    return drift


def _is_free(directory: str, occupied: set[str], claimed: set[str]) -> bool:
    """Not a mapped module path, not a move target already claimed."""
    return directory not in occupied and directory not in claimed


def _nested(rel: str, roots: set[str]) -> bool:
    """True when ``rel`` sits inside (or is) any of ``roots``."""
    return any(
        rel == root or rel.startswith(root + "/") for root in roots if root
    )


def _basename(rel: str) -> str:
    return rel.rsplit("/", 1)[-1]


def _similar(a: str, b: str) -> bool:
    """Loose directory-name match (controller ruling 2): prefix/suffix
    containment or levenshtein <= 2."""
    if a == b:
        return True
    if len(a) < NAME_MIN_LEN or len(b) < NAME_MIN_LEN:
        return False
    return (
        a.startswith(b)
        or b.startswith(a)
        or a.endswith(b)
        or b.endswith(a)
        or _levenshtein(a, b) <= MAX_MOVE_DISTANCE
    )


def _levenshtein(a: str, b: str) -> int:
    """Edit distance with a single rolling row -- stdlib-only on purpose."""
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        current = [i]
        for j, char_b in enumerate(b, 1):
            current.append(min(
                previous[j] + 1,        # deletion
                current[j - 1] + 1,     # insertion
                previous[j - 1] + (char_a != char_b),  # substitution
            ))
        previous = current
    return previous[-1]


def _marker_dirs(root: str) -> tuple[dict[str, str], bool]:
    """``{rel dir: first module-marker file in it}`` for the whole tree.

    Bounded by the same PRUNED_DIRS / MAX_DEPTH / MAX_FILES_WALKED caps as
    ``scan_repo`` (reused, not duplicated); the marker order is the
    LANGUAGE_MARKERS order, so the result is deterministic. Returns
    ``(found, walk_truncated)`` — the flag is True when the file-count cap
    stopped the walk, so the caller can note the partial draft.
    """
    found: dict[str, str] = {}
    files_seen = 0
    walk_truncated = False
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1
        if depth >= MAX_DEPTH:
            dirnames[:] = []
        dirnames[:] = sorted(d for d in dirnames if d not in PRUNED_DIRS)
        names = set(filenames)
        for marker in MODULE_MARKERS:
            if marker in names:
                if rel_dir != ".":  # the repo root itself is not a module
                    found[rel_dir.replace(os.sep, "/")] = marker
                break
        files_seen += len(filenames)
        if files_seen > MAX_FILES_WALKED:
            walk_truncated = True  # cap reached: partial draft, as scan_repo
            break
    return found, walk_truncated
