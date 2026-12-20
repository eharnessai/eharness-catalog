"""Manifest writing and update/conflict logic (spec contract 2).

``write_manifest`` is the init path: takes the in-memory render output,
writes every file to disk, then writes ``scaffold.manifest.yaml`` LAST so a
crash mid-write never leaves a manifest claiming files that do not exist.
``update`` re-renders, compares on-disk hashes against the manifest, and
refuses to overwrite anything a human has touched -- conflicts land in the
report for a human decision (keep local edit, or regenerate). No auto-merge.

Hashes: every hash in the manifest is ``sha256:<hex>`` of the UTF-8 bytes.
``profile_hash`` canonicalizes the profile as ``yaml.safe_dump(profile,
sort_keys=True)`` (sorted-keys dump, default style) encoded UTF-8 -- stable
across runs and dict insertion order.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from analyzers.drift import detect_drift
from generators.conduct import CONDUCT_IR_TEMPLATE
from generators.enforce import CHECK_SCRIPT_TEMPLATE
from generators.paths import (
    CHECK_SCRIPT_NAME,
    CONDUCT_IR_NAME,
    LEGACY_ARTIFACTS,
    MANIFEST_NAME,
    NAV_SNIPPET_NAME,
    PRESERVED_SNAPSHOT_NAME,
    SCAFFOLD_README_NAME,
)
from generators.preserved import (
    audit_disk_preserved,
    audit_report,
    format_error,
    is_generated,
    lost_lines,
    save_snapshot,
)
from generators.harness import AGENT_DIR, AGENT_PREFIX, SNIPPET_PATH
from generators.render import (
    ADR_TEMPLATE,
    AGENTS_MD_PATH,
    HARNESS_AGENT_TEMPLATE,
    HARNESS_SNIPPET_TEMPLATE,
    MODULE_AGENTS_TEMPLATE,
    OPTIONAL_TARGETS,
    RENDER_TARGETS,
    SKILL_SKELETON_TEMPLATE,
    SKILLS_DIR,
    navigation_snippet,
)

# Dynamic-path templates: outputs recognised by the recorded template name
# in the manifest (their paths are per-profile, so retirement cannot rely
# on a static path set).
_DYNAMIC_TEMPLATES = frozenset(
    {MODULE_AGENTS_TEMPLATE, ADR_TEMPLATE, SKILL_SKELETON_TEMPLATE,
     HARNESS_AGENT_TEMPLATE}
)

# Canonical render-target paths (the path column of RENDER_TARGETS) plus
# opt-in target paths (vendor-shims, scoped rules) — retirement logic must
# cover both.
# CI pack (T15): the check script is generated output too — retire covers
# it like any other target when the fresh render stops producing it.
_RENDER_TARGET_PATHS = frozenset(
    [path for path, _template in RENDER_TARGETS]
    + [path for path, _template, _vendor in OPTIONAL_TARGETS.values()]
    + [CHECK_SCRIPT_NAME, SCAFFOLD_README_NAME]
    # Conduct IR (opt-in): rendered by render_all when the prose
    # regulation renders; retire must cover it like any other target.
    + [CONDUCT_IR_NAME]
    # Harness snippets (Task 11): static paths, rendered only when the
    # profile's harnesses and data produce at least one fragment — retire
    # must cover them like any other known target.
    + list(SNIPPET_PATH.values())
)

# The marker that proves a file is scaffold's own output from a previous
# generation (Task 12): init over its own output is the normal upgrade
# path; a file at a harness output path WITHOUT this marker is the
# client's hand-written file and is never overwritten.
GENERATED_MARKER = "scaffold: generated"


def _is_harness_output(rel_path: str) -> bool:
    """True for the harness output paths (Task 12): a ``scaffold-*.md``
    agent file under one of the AGENT_DIR directories, or a per-runtime
    snippet ``.scaffold/harness/<harness>.md``. Only these are guarded —
    every other canonical target is init's own territory."""
    parent, _sep, basename = str(rel_path).rpartition("/")
    if parent in AGENT_DIR.values() and basename.startswith(AGENT_PREFIX):
        return True
    return str(rel_path) in set(SNIPPET_PATH.values())


def _guard_handwritten_harness_outputs(
    root: str,
    rendered: dict[str, str],
    skip_zones: list,
) -> None:
    """Refuse init when a harness output path already holds a hand-written
    file (Task 12). Runs with the other pre-write guards, before the write
    loop AND before the adopt snapshot (the only write the earlier guards
    may make), so nothing at all is written when it fires — not even files
    that come earlier in ``rendered``. A file carrying the ``scaffold:
    generated`` marker (a previous generation's own output) is overwritten
    as usual; paths that would not be written anyway (skip zones) are not
    guarded — AGENTS.md itself is never a harness output path, so the
    augment-preserve case needs no branch here. Raises ManifestError
    naming the offending path; the file is left byte-identical on disk.
    """
    for rel_path in rendered:
        if _in_skip_zones(rel_path, skip_zones):
            continue
        if not _is_harness_output(rel_path):
            continue
        existing = Path(root) / _safe_rel_path(rel_path)
        if not existing.is_file():
            continue
        text = existing.read_bytes().decode("utf-8", errors="replace")
        if GENERATED_MARKER in text:
            continue
        raise ManifestError(
            f"{rel_path}: файл уже существует и не содержит маркера "
            "'scaffold: generated' — это не сгенерированный scaffold-ом "
            "файл, и init его не перезаписывает (файл оставлен нетронутым); "
            "удалите или перенесите его вручную, либо добавьте путь в skip"
        )


# Генерация только в ветку клиента (ISSUES #2): ни init, ни update не пишут
# в дефолтную ветку — guard в write_manifest/update, не на совести агента.
DEFAULT_BRANCHES = ("main", "master")

# template name per output path, from the canonical mappings.
_TEMPLATE_BY_PATH: dict[str, str] = {
    **dict(RENDER_TARGETS),
    **{path: template for path, template, _vendor in OPTIONAL_TARGETS.values()},
    CHECK_SCRIPT_NAME: CHECK_SCRIPT_TEMPLATE,
    SCAFFOLD_README_NAME: "readme-map.j2",
    # Conduct IR (opt-in): JSON document, serialized by its own template
    # (the `generated` key carries the marker; no header wrap).
    CONDUCT_IR_NAME: CONDUCT_IR_TEMPLATE,
    # Harness snippets (Task 11): one shared template for every snippet path.
    **{path: HARNESS_SNIPPET_TEMPLATE for path in SNIPPET_PATH.values()},
}

def _template_for(path: str) -> str:
    """Template name for the manifest `template` column; dynamic outputs
    (e.g. nested per-module AGENTS.md) recognised by path shape."""
    if path in _TEMPLATE_BY_PATH:
        return _TEMPLATE_BY_PATH[path]
    if path != AGENTS_MD_PATH and path.endswith("/AGENTS.md"):
        return "module-agents.j2"
    if path.endswith(".md") and "/" in path:
        # Per-runtime agent files (Task 10): scaffold-<role>.md under one of
        # the harness agent directories; the per-role body templates are
        # includes of the one shared agent template.
        parent, _sep, basename = path.rpartition("/")
        if (
            parent in AGENT_DIR.values()
            and basename.startswith(AGENT_PREFIX)
        ):
            return HARNESS_AGENT_TEMPLATE
    if path.startswith("docs/decisions/ADR-") and path.endswith(".md"):
        return ADR_TEMPLATE
    if path.startswith(f"{SKILLS_DIR}/") and path.endswith("/SKILL.md"):
        return SKILL_SKELETON_TEMPLATE
    return "unknown"


class InitRequired(Exception):  # noqa: N818 - name fixed by the task brief/spec
    """Update requested but no scaffold.manifest.yaml exists at the root.

    The client repo was never initialized (or the manifest was deleted);
    run init (write_manifest) first.
    """


class ManifestError(ValueError):
    """Manifest is present but unreadable or structurally invalid."""


def _sha256_hex(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def profile_hash(profile: dict) -> str:
    """Canonical profile hash: sha256 over the sorted-keys YAML dump.

    Canonicalization is fixed: ``yaml.safe_dump(profile, sort_keys=True)``,
    UTF-8 encoded. Any other serialization is a different hash.
    """
    canonical = yaml.safe_dump(profile, sort_keys=True).encode("utf-8")
    return _sha256_hex(canonical)


def _normalize(rel: str) -> str:
    return str(rel).strip("/")


def _in_skip_zones(rel_path: str, skip_zones: list) -> bool:
    norm = _normalize(rel_path)
    for zone in skip_zones:
        zone_norm = _normalize(str(zone))
        if not zone_norm:
            continue
        if norm == zone_norm or norm.startswith(zone_norm + "/"):
            return True
    return False


def _safe_rel_path(rel: str) -> Path:
    """Reject anything that would escape the target root."""
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        raise ManifestError(f"refusing to write outside root: {rel!r}")
    return p


def guard_branch(root: str) -> str | None:
    """Refuse to write into a default branch (ISSUES #2).

    Raises ManifestError when HEAD is on main/master (or detached — a detached
    HEAD is not a client working branch either). Outside a git repo the guard
    is a no-op: there is nothing to protect and init into a non-repo is the
    caller's explicit choice. Returns the branch name for the run report.
    """
    try:
        r = subprocess.run(
            ["git", "-C", str(root), "branch", "--show-current"],
            capture_output=True, text=True,
        )
    except OSError:
        return None  # no git binary — cannot verify, do not block
    if r.returncode != 0:
        return None  # not a git repo
    branch = r.stdout.strip()
    if not branch:
        raise ManifestError(
            "detached HEAD — checkout a client working branch before generation"
        )
    if branch in DEFAULT_BRANCHES:
        raise ManifestError(
            f"refusing to generate into default branch '{branch}' — "
            "checkout a client working branch first"
        )
    return branch


def check_legacy_artifacts(root: str) -> None:
    """Refuse init while a previous-generation init scheme lingers (S-7).

    Old runs wrote control files to the repo root; if they stay, update looks
    at .scaffold/ only and silently re-inits while orphans rot. The error IS
    the interview question: human decides delete vs move to .scaffold/.
    """
    stale = [name for name in LEGACY_ARTIFACTS if (Path(root) / name).is_file()]
    if stale:
        raise ManifestError(
            "legacy scaffold artifacts in the repo root: "
            + ", ".join(stale)
            + " — от предыдущей схемы init; реши их судьбу (удалить или "
            "перенести в .scaffold/) до генерации"
        )


def merge_skips(
    render_records: list[dict], manifest_skips: list[FileAction]
) -> list[FileAction]:
    """Single report point for skips (S-6): render-level (target_skips,
    docs-map, contracts-map) + manifest-level (skip zones, augment-preserved).
    Same path twice = one record; the render reason wins (more specific).
    """
    merged: dict[str, FileAction] = {
        rec["path"]: FileAction(rec["path"], rec["reason"])
        for rec in render_records
    }
    for action in manifest_skips:
        merged.setdefault(action.path, action)
    return [merged[path] for path in sorted(merged)]


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".scaffold-tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


# ── Report ───────────────────────────────────────────────────────────────────


@dataclass
class FileAction:
    """One file outcome: path plus a human-readable reason."""

    path: str
    reason: str
    # Conflict resolution choices (contract 2); empty for non-conflicts.
    options: tuple[str, ...] = ()

    def __str__(self) -> str:
        line = f"{self.path}: {self.reason}"
        if self.options:
            line += f" [choose: {' | '.join(self.options)}]"
        return line


@dataclass
class UpdateReport:
    """Outcome of an update run, ready for the run report (metrics v1)."""

    created: list[FileAction] = field(default_factory=list)
    proposed: list[FileAction] = field(default_factory=list)
    updated: list[FileAction] = field(default_factory=list)
    retired: list[FileAction] = field(default_factory=list)
    skipped: list[FileAction] = field(default_factory=list)
    conflicts: list[FileAction] = field(default_factory=list)
    # T17 drift: карта модулей vs фактическое дерево (detect_drift draft);
    # read-only предложения с provenance — решение за человеком.
    drift: dict = field(default_factory=dict)

    @property
    def has_conflicts(self) -> bool:
        return bool(self.conflicts)

    def summary(self) -> str:
        lines: list[str] = []
        for title, actions in (
            ("created", self.created),
            ("proposed", self.proposed),
            ("updated", self.updated),
            ("retired", self.retired),
            ("skipped", self.skipped),
            ("conflicts", self.conflicts),
        ):
            if actions:
                lines.append(f"{title} ({len(actions)}):")
                lines.extend(f"  - {action}" for action in actions)
            else:
                lines.append(f"{title} (0)")
        lines.extend(_drift_lines(self.drift))
        return "\n".join(lines)


def _drift_lines(drift: dict) -> list[str]:
    """The Drift block of the update summary (controller ruling 4).

    Non-empty drift: a drift heading with three sections (переехал /
    исчез / новый модуль без описания), every suggestion carrying
    scan.py-style provenance. Empty drift: a single line -- «расхождений
    нет», not an empty block.
    """
    moved = drift.get("moved") or []
    vanished = drift.get("vanished") or []
    new = drift.get("new") or []
    note = drift.get("note")
    if not (moved or vanished or new) and not note:
        return ["drift: расхождений нет"]
    lines = ["drift (карта модулей vs дерево; генератор профиль не правит — решение за человеком):"]
    for title, section in (
        ("переехал", [
            f"  - {item['from']} -> {item['to']}: обнови profile.modules[].path "
            f"(доказательство: {item['evidence']} найден, "
            f"profile указывает {item['from']})"
            for item in moved
        ]),
        ("исчез", [
            f"  - {item['path']}: каталога нет, кандидат на перенос не найден — "
            f"удали из profile.modules или проверь переименование "
            f"(profile.modules[].path = {item['evidence']})"
            for item in vanished
        ]),
        ("новый модуль без описания", [
            f"  - {item['path']}: добавь описание в profile.modules "
            f"(доказательство: {item['evidence']} найден)"
            for item in new
        ]),
    ):
        if section:
            lines.append(f"  {title} ({len(section)}):")
            lines.extend(section)
        else:
            lines.append(f"  {title} (0)")
    if note:
        # Walk cap hit (detect_drift): the findings above may be incomplete.
        lines.append(f"  примечание: {note}")
    return lines


# ── Manifest IO ──────────────────────────────────────────────────────────────


def manifest_path(root: str) -> Path:
    return Path(root) / MANIFEST_NAME


def read_manifest(root: str) -> dict:
    """Read and minimally validate the manifest. Raises InitRequired if absent."""
    path = manifest_path(root)
    if not path.is_file():
        raise InitRequired(
            f"no {MANIFEST_NAME} under {root} — run init (write_manifest) first"
        )
    try:
        manifest = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ManifestError(f"invalid YAML in {path}: {exc}") from exc
    if not isinstance(manifest, dict) or not isinstance(
        manifest.get("files"), list
    ):
        raise ManifestError(f"manifest {path} is missing the files list")
    return manifest


def _manifest_files(manifest: dict) -> dict[str, str]:
    """{path: recorded hash} from the manifest files list."""
    return {
        str(entry.get("path", "")): str(entry.get("hash", ""))
        for entry in manifest["files"]
        if entry.get("path")
    }


def _build_manifest(
    profile: dict,
    adapter_version: str,
    template_version: str,
    written: dict[str, str],
) -> str:
    """Serialize the manifest; ``written`` is {rel path: content hash}."""
    manifest = {
        "adapter_version": adapter_version,
        "template_version": template_version,
        "mode": (profile.get("meta") or {}).get("mode", ""),
        "profile_hash": profile_hash(profile),
        "files": [
            {
                "path": path,
                "template": _template_for(path),
                "hash": digest,
            }
            for path, digest in sorted(written.items())
        ],
    }
    return yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True)


# ── Public API ───────────────────────────────────────────────────────────────


def write_manifest(
    root: str,
    rendered: dict[str, str],
    profile: dict,
    adapter_version: str,
    template_version: str,
) -> list[FileAction]:
    """Init path: write every rendered file, then the manifest LAST.

    Refuses to run on a default branch (guard_branch). In ``augment`` mode an
    existing hand-written AGENTS.md is never overwritten (ISSUES #3): the file
    is dropped from the render and reported as a skip — update will later
    propose it instead of touching it. Skip zones (profile['skip']) are never
    created. Raises ManifestError on a path that would escape ``root``. The
    manifest records only files that were actually written, so update never
    touches skipped zones.

    Harness outputs (Task 12): a hand-written file at a harness output
    path — a ``scaffold-*.md`` agent file under one of the AGENT_DIR
    directories, or a snippet ``.scaffold/harness/<harness>.md`` — is
    never overwritten: the guard (with the other pre-write guards, before
    the write loop) raises ManifestError naming the path and nothing at
    all is written. A file carrying the ``scaffold: generated`` marker (a
    previous generation's own output) is overwritten as usual.

    Adopt handover (client-loss fix): when the generated AGENTS.md will
    actually replace a HAND-WRITTEN file on disk, the old text is
    snapshotted FIRST to PRESERVED_SNAPSHOT_NAME (never overwritten,
    outside the manifest), then every rule line of the snapshot must be
    found in the fresh render — unless its block is waived by the human
    via profile.adopt_waivers. Independently of the snapshot, the
    ``## Preserved`` section of ANY existing AGENTS.md on disk (hand-written
    or generated by a previous run) is checked against the fresh render's
    Preserved section the same way — a Preserved rule the fresh render
    drops raises ManifestError BEFORE any file is written. The snapshot
    itself MAY already be written when the error fires: it is taken before
    the audit, on purpose; no generated file and no manifest is written on
    error. A generated
    AGENTS.md (scaffold marker) without a Preserved section is pure
    handover-free upgrade territory: upgrading it is the normal
    template-change path, its manual edits are caught by the manifest hash
    conflict.

    Returns the init skips (augment-preserved AGENTS.md, skip zones) for the
    run report; merge with render_skips via merge_skips before printing.
    """
    guard_branch(root)
    check_legacy_artifacts(root)
    mode = (profile.get("meta") or {}).get("mode", "")
    augment_preserve = (
        mode == "augment" and (Path(root) / AGENTS_MD_PATH).is_file()
    )

    skip_zones = list(profile.get("skip") or [])
    written: dict[str, str] = {}
    skips: list[FileAction] = []

    # Adopt handover guards, BEFORE the first write. First, the Preserved
    # section of the file the render is about to replace — hand-written or
    # generated by a previous run alike — must survive into the fresh
    # render. Then, for a hand-written file only (a generated one carries
    # the scaffold marker: upgrading it is the normal path, not a loss),
    # snapshot the old text and demand the same for every rule line.
    agents_will_be_written = (
        AGENTS_MD_PATH in rendered
        and not augment_preserve
        and not _in_skip_zones(AGENTS_MD_PATH, skip_zones)
    )
    disk_agents = Path(root) / AGENTS_MD_PATH
    disk_agents_text = (
        disk_agents.read_text(encoding="utf-8")
        if disk_agents.is_file()
        else None
    )
    waivers = list(profile.get("adopt_waivers") or [])
    if agents_will_be_written and disk_agents_text is not None:
        result = audit_disk_preserved(
            disk_agents_text, rendered[AGENTS_MD_PATH], waivers
        )
        if not result["ok"]:
            raise ManifestError(format_error(result))

    # Harness outputs guard (Task 12): a hand-written file at an agent or
    # snippet path is never overwritten — raise BEFORE the first write,
    # including before the adopt snapshot below: when this guard fires,
    # nothing at all has been written (ruling 1).
    _guard_handwritten_harness_outputs(root, rendered, skip_zones)

    if (
        agents_will_be_written
        and disk_agents_text is not None
        and not is_generated(disk_agents_text)
    ):
        save_snapshot(root, disk_agents_text)
        result = lost_lines(
            (Path(root) / PRESERVED_SNAPSHOT_NAME).read_text(
                encoding="utf-8"
            ),
            rendered[AGENTS_MD_PATH],
            waivers,
        )
        if not result["ok"]:
            raise ManifestError(format_error(result))

    for rel_path in rendered:
        if augment_preserve and rel_path == AGENTS_MD_PATH:
            skips.append(FileAction(
                rel_path,
                "augment mode: existing hand-written AGENTS.md preserved, "
                "not overwritten (adopt or explicit consent to replace)",
            ))
            continue
        if _in_skip_zones(rel_path, skip_zones):
            skips.append(FileAction(
                rel_path, "skipped by human decision (skip zone)"
            ))
            continue  # not created: skipped by human decision
        target = Path(root) / _safe_rel_path(rel_path)
        content = rendered[rel_path]
        _atomic_write(target, content)
        written[rel_path] = _sha256_hex(content.encode("utf-8"))

    # S-1: in augment mode the Navigation section (pointers to ai/*) would be
    # lost with the preserved AGENTS.md — hand the human a ready snippet.
    # Recorded in the manifest so update refreshes it as targets change.
    if augment_preserve:
        snippet = navigation_snippet(profile)
        if snippet:
            _atomic_write(Path(root) / NAV_SNIPPET_NAME, snippet)
            written[NAV_SNIPPET_NAME] = _sha256_hex(snippet.encode("utf-8"))
            skips.append(FileAction(
                NAV_SNIPPET_NAME,
                "augment mode: Navigation сниппет записан — вставь его "
                "в AGENTS.md клиента (и линк в карту документации), "
                "update будет его обновлять",
            ))

    # Manifest LAST: it must never describe files that failed to land.
    _atomic_write(manifest_path(root), _build_manifest(
        profile, adapter_version, template_version, written
    ))
    return skips


def update(
    root: str,
    rendered: dict[str, str],
    profile: dict,
    adapter_version: str,
    template_version: str,
) -> UpdateReport:
    """Re-render and reconcile against the manifest (contract 2).

    Per manifest file: hash unchanged and content identical -> untouched;
    hash unchanged but rendered content differs -> overwritten (updated);
    on-disk hash differs from the manifest (manual edit) or the file is
    gone (deleted by client) -> CONFLICT, left untouched, reported with the
    two resolution options. Targets not yet in the manifest -> proposed (not written).
    Skip zones are never written and reported as skipped by human decision.
    Manifest entries that are known render targets but absent from the fresh
    render (the profile no longer generates them, e.g. a docs_layout flip)
    are RETIRED: dropped from the rewritten manifest and reported as
    ``retired`` -- the file itself is left on disk for a human to delete.
    Entries that are neither rendered nor known render targets stay
    untouched (defensive: the manifest may record paths this version of the
    adapter does not know).
    After the delta scan the module map (profile.modules[].path) is
    compared with the actual tree (T17, detect_drift): moved / vanished /
    new modules land in report.drift as read-only suggestions with
    provenance -- the generator never edits the profile or repo files
    itself, a human decides.
    The manifest is rewritten LAST even on conflicts, so unresolved
    conflicts keep failing hash comparison on every subsequent update.

    Adopt handover guards (client-loss fix), both BEFORE any write and
    both raising ManifestError: the snapshot rules must survive into the
    fresh AGENTS.md render, and the ``## Preserved`` section on disk
    (including rules a human added by hand after init) must survive into
    the fresh render's Preserved section. profile.adopt_waivers is the
    human's permission to lose a block.
    """
    guard_branch(root)
    manifest = read_manifest(root)
    recorded = _manifest_files(manifest)
    skip_zones = list(profile.get("skip") or [])

    # Adopt handover guards: audit before the write loop touches anything.
    audit = audit_report(root, rendered, profile)
    if not audit["ok"]:
        raise ManifestError(format_error(audit))

    report = UpdateReport()

    # Retire manifest entries the fresh render no longer produces, so they
    # do not linger un-checked forever. Never deletes the file on disk.
    # Covers canonical targets, opt-in shims, and dynamic outputs (nested
    # module AGENTS.md, recognised by the recorded template name).
    recorded_templates = {
        str(entry.get("path", "")): str(entry.get("template", ""))
        for entry in manifest["files"]
        if entry.get("path")
    }
    for rel_path in list(recorded):
        if rel_path not in rendered and (
            rel_path in _RENDER_TARGET_PATHS
            or recorded_templates.get(rel_path) in _DYNAMIC_TEMPLATES
        ):
            del recorded[rel_path]
            report.retired.append(FileAction(
                rel_path,
                "no longer generated (absent from the fresh render); "
                "left on disk for human deletion",
            ))

    for rel_path in rendered:
        if _in_skip_zones(rel_path, skip_zones):
            report.skipped.append(
                FileAction(rel_path, "skipped by human decision (skip zone)")
            )
            continue

        target = Path(root) / _safe_rel_path(rel_path)
        content = rendered[rel_path]
        new_digest = _sha256_hex(content.encode("utf-8"))
        exists = target.is_file()
        disk_digest = _sha256_hex(target.read_bytes()) if exists else None

        if rel_path not in recorded:
            # Target absent from the manifest: writing it here would let an
            # update silently overwrite files the adapter does not own (for
            # example a client's hand-written AGENTS.md skipped at init).
            # Proposed only - a human adds it via re-init or explicit consent.
            report.proposed.append(FileAction(
                rel_path,
                "target not in manifest; not written (requires re-init or explicit consent)",
            ))
        elif not exists:
            report.conflicts.append(FileAction(
                rel_path,
                "file deleted by client; regenerate or restore it",
                options=("keep-deleted", "regenerate"),
            ))
        elif disk_digest != recorded[rel_path]:
            report.conflicts.append(FileAction(
                rel_path,
                "manual edit detected (on-disk hash differs from manifest)",
                options=("keep-local", "regenerate"),
            ))
        elif disk_digest == new_digest:
            report.skipped.append(
                FileAction(rel_path, "identical to the fresh render")
            )
        else:
            _atomic_write(target, content)
            report.updated.append(
                FileAction(rel_path, "regenerated from updated templates/profile")
            )
            recorded[rel_path] = new_digest

    # T17: drift-детект после скана дельты — карта модулей vs фактическое
    # дерево. Read-only: только блок «предложения с provenance» в отчёте
    # (на init не нужен — профиль рождается из скана).
    report.drift = detect_drift(root, profile)

    # S-1: refresh the augment navigation snippet with the fresh render —
    # init recorded it in the manifest exactly so update keeps it current.
    mode = (profile.get("meta") or {}).get("mode", "")
    if mode == "augment" and AGENTS_MD_PATH not in recorded:
        snippet = navigation_snippet(profile)
        if snippet:
            _atomic_write(Path(root) / NAV_SNIPPET_NAME, snippet)
            recorded[NAV_SNIPPET_NAME] = _sha256_hex(snippet.encode("utf-8"))
            report.updated.append(FileAction(
                NAV_SNIPPET_NAME,
                "navigation snippet refreshed (augment mode)",
            ))

    # Manifest LAST, with the hashes that now describe reality on disk.
    # Conflicted files keep their old manifest hash, so they stay flagged
    # until a human resolves them.
    _atomic_write(manifest_path(root), _build_manifest(
        profile, adapter_version, template_version,
        {path: digest for path, digest in recorded.items()},
    ))
    return report
