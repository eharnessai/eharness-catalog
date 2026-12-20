"""Deterministic packaging of the scaffold skill (T20).

Builds a distributable tar.gz under ``dist/`` with the neutral layout
``scaffold/SKILL.md + analyzers/ + generators/ + templates/ +
scaffold.profile.schema.yaml`` — the archive root is the skill name, so an
installer can unpack it straight into a client repo's ``.agents/skills/``
yielding ``.agents/skills/scaffold/``. The витрина (catalog-admin) remains
the primary canon channel; this package is an additional distribution
artifact.

Determinism: for a fixed SOURCE_DATE_EPOCH two builds of the same tree are
byte-identical. All tar members get mtime=SOURCE_DATE_EPOCH (env var,
default 0), uid/gid 0, empty uname/gname, fixed modes, sorted order; the
gzip stream uses mtime=0 and the archive embeds a MANIFEST.txt with
per-file sha256 sums.

``gh skill`` is not a command in the installed gh (or gh may be absent):
validate is therefore implemented locally as structural checks
(--check): SKILL.md frontmatter (name/description), presence of the canon
directories, non-empty templates, and no dev-side files (tests/,
__pycache__, .pytest_cache) in the packaged set.

Usage:
    python3 scripts/package.py            # build dist/scaffold.tar.gz + dist/scaffold.manifest.json
    python3 scripts/package.py --check    # structural checks only, no build
"""

import gzip
import hashlib
import io
import json
import os
import sys
import tarfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"
DIST_DIR = SKILL_ROOT / "dist"
ARCHIVE_NAME = "scaffold.tar.gz"
MANIFEST_NAME = "scaffold.manifest.json"
PACKAGE_NAME = "scaffold"

# Canon files/dirs that go into the package (dev-side tests/ excluded: the
# archive is a distribution artifact, the pytest suite lives in the catalog
# repo and no installed validator demands it).
CANON_DIRS = ("analyzers", "generators", "templates")
CANON_FILES = ("SKILL.md", "scaffold.profile.schema.yaml")

FORBIDDEN_PARTS = ("tests", "__pycache__", ".pytest_cache")

DIR_MODE = 0o755
FILE_MODE = 0o644


def source_date_epoch() -> int:
    """SOURCE_DATE_EPOCH from the environment, 0 when unset/invalid."""
    raw = os.environ.get("SOURCE_DATE_EPOCH", "")
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


def collect_canon_files(root: Path = SKILL_ROOT) -> list[Path]:
    """The packaged file set, sorted by relative path (deterministic order).

    Explicitly excludes dev-side artifacts even if they appear inside canon
    directories (e.g. analyzers/__pycache__/).
    """
    files: list[Path] = []
    for name in CANON_FILES:
        files.append(root / name)
    for dirname in CANON_DIRS:
        for path in sorted((root / dirname).rglob("*")):
            if path.is_file():
                files.append(path)
    out = []
    for path in files:
        rel = path.relative_to(root)
        if "__pycache__" in rel.parts or path.suffix == ".pyc":
            continue
        out.append(path)
    return sorted(out, key=lambda p: p.relative_to(root).as_posix())


def structural_checks(root: Path = SKILL_ROOT) -> list[str]:
    """Local stand-in for ``gh skill validate`` (gh skill unavailable).

    Returns a list of human-readable problems; empty list == packageable.
    """
    errors: list[str] = []

    skill_md = root / "SKILL.md"
    if not skill_md.is_file():
        return [f"missing {skill_md}"]

    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---"):
        errors.append("SKILL.md: no YAML frontmatter (must start with ---)")
    else:
        try:
            import yaml

            frontmatter = yaml.safe_load(text[3:].split("---", 1)[0])
        except Exception as exc:  # noqa: BLE001 - report, don't crash
            frontmatter = None
            errors.append(f"SKILL.md: unparsable frontmatter: {exc}")
        if isinstance(frontmatter, dict):
            if frontmatter.get("name") != PACKAGE_NAME:
                errors.append(
                    f"SKILL.md frontmatter: name must be {PACKAGE_NAME!r}, "
                    f"got {frontmatter.get('name')!r}"
                )
            description = frontmatter.get("description")
            if not isinstance(description, str) or not description.strip():
                errors.append("SKILL.md frontmatter: description is empty")

    for name in CANON_FILES:
        if not (root / name).is_file():
            errors.append(f"missing canon file: {name}")
    for dirname in CANON_DIRS:
        d = root / dirname
        if not d.is_dir():
            errors.append(f"missing canon dir: {dirname}/")
    templates = root / "templates"
    if templates.is_dir() and not list(templates.glob("*.j2")):
        errors.append("templates/: no .j2 templates")

    packaged = collect_canon_files(root)
    for path in packaged:
        rel = path.relative_to(root)
        # Match path components, not substrings: a legitimate path like
        # latests/foo.j2 must not trip the "tests" marker.
        if (
            any(part in FORBIDDEN_PARTS for part in rel.parts)
            or path.suffix == ".pyc"
        ):
            errors.append(f"dev-side file in package set: {rel.as_posix()}")
    if not packaged:
        errors.append("package set is empty")

    return errors


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_archive(
    root: Path = SKILL_ROOT,
    out_dir: Path = DIST_DIR,
    epoch: int | None = None,
) -> tuple[Path, dict]:
    """Build the deterministic tar.gz + manifest, return their paths.

    Every member gets mtime=epoch, uid/gid 0, empty owner names, fixed
    modes; members are written in sorted order and the gzip stream carries
    mtime=0. A MANIFEST.txt (paths + sha256, no self-hash) is embedded as
    the last member.
    """
    if epoch is None:
        epoch = source_date_epoch()
    files = collect_canon_files(root)
    errors = structural_checks(root)
    if errors:
        raise RuntimeError("structural checks failed: " + "; ".join(errors))

    entries: list[tuple[str, bytes]] = []
    for path in files:
        rel = path.relative_to(root).as_posix()
        entries.append((f"{PACKAGE_NAME}/{rel}", path.read_bytes()))

    manifest_lines = [
        f"{_sha256(data)}  {name}" for name, data in sorted(entries, key=lambda e: e[0])
    ]
    entries.append(
        (f"{PACKAGE_NAME}/MANIFEST.txt", ("\n".join(manifest_lines) + "\n").encode())
    )

    buf = io.BytesIO()
    with tarfile.open(
        fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT
    ) as tar:
        # Directory member first so extraction works even with --no-same-owner
        # stripping parents, then files in sorted order.
        dirinfo = tarfile.TarInfo(name=f"{PACKAGE_NAME}/")
        dirinfo.type = tarfile.DIRTYPE
        dirinfo.mode = DIR_MODE
        dirinfo.mtime = epoch
        dirinfo.uid = dirinfo.gid = 0
        dirinfo.uname = dirinfo.gname = ""
        tar.addfile(dirinfo)
        for name, data in sorted(entries, key=lambda e: e[0]):
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mode = FILE_MODE
            info.mtime = epoch
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tar.addfile(info, io.BytesIO(data))

    tar_bytes = buf.getvalue()
    out_dir.mkdir(parents=True, exist_ok=True)
    archive_path = out_dir / ARCHIVE_NAME
    with open(archive_path, "wb") as raw:
        with gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9
        ) as gz:
            gz.write(tar_bytes)

    manifest = {
        "archive": ARCHIVE_NAME,
        "archive_sha256": _sha256(archive_path.read_bytes()),
        "layout_root": f".agents/skills/{PACKAGE_NAME}/",
        "source_date_epoch": epoch,
        "files": [
            {"path": name, "sha256": _sha256(data)}
            for name, data in sorted(entries, key=lambda e: e[0])
        ],
    }
    manifest_path = out_dir / MANIFEST_NAME
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return archive_path, manifest_path


INSTALL_HINT = f"""Manual install (gh skill unavailable on this machine):

    mkdir -p .agents/skills
    tar -xzf {ARCHIVE_NAME} -C .agents/skills

yields .agents/skills/{PACKAGE_NAME}/SKILL.md (+ analyzers/, generators/,
templates/, scaffold.profile.schema.yaml, MANIFEST.txt).
"""


def main(argv: list[str]) -> int:
    if "--check" in argv:
        errors = structural_checks()
        if errors:
            for err in errors:
                print(f"FAIL: {err}", file=sys.stderr)
            return 1
        print(f"OK: {len(collect_canon_files())} files packageable")
        return 0
    archive_path, manifest_path = build_archive()
    print(f"built {archive_path}")
    print(f"built {manifest_path}")
    print(INSTALL_HINT, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
