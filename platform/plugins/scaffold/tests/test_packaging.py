"""Tests for the deterministic distribution package (T20).

Covers: structural checks (local stand-in for the unavailable
``gh skill validate``), archive layout, byte-identical rebuilds under a
fixed SOURCE_DATE_EPOCH, and manifest consistency. The build runs in a
tmp copy so ``dist/`` is never touched by the suite.
"""

import hashlib
import importlib.util
import io
import shutil
import tarfile
from pathlib import Path

import pytest

SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"

_SPEC = importlib.util.spec_from_file_location(
    "package_skill",
    Path(__file__).resolve().parent.parent / "scripts" / "package.py",
)
package_skill = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(package_skill)


@pytest.fixture()
def skill_copy(tmp_path: Path) -> Path:
    """A canon-only copy of the skill (no tests/, no caches) in tmp_path."""
    dst = tmp_path / "scaffold"
    dst.mkdir()
    shutil.copy2(SKILL_ROOT / "SKILL.md", dst / "SKILL.md")
    shutil.copy2(SKILL_ROOT / "scaffold.profile.schema.yaml", dst)
    for dirname in ("analyzers", "generators", "templates"):
        shutil.copytree(SKILL_ROOT / dirname, dst / dirname)
    return dst


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_structural_checks_pass_on_canon(skill_copy: Path) -> None:
    assert package_skill.structural_checks(skill_copy) == []


def test_structural_checks_fail_without_frontmatter(skill_copy: Path) -> None:
    (skill_copy / "SKILL.md").write_text("# no frontmatter\n", encoding="utf-8")
    errors = package_skill.structural_checks(skill_copy)
    assert any("frontmatter" in e for e in errors)


def test_structural_checks_fail_on_wrong_name(skill_copy: Path) -> None:
    text = (skill_copy / "SKILL.md").read_text(encoding="utf-8")
    (skill_copy / "SKILL.md").write_text(
        text.replace("name: scaffold", "name: other", 1), encoding="utf-8"
    )
    errors = package_skill.structural_checks(skill_copy)
    assert any("name must be" in e for e in errors)


def test_structural_checks_fail_without_templates(skill_copy: Path) -> None:
    shutil.rmtree(skill_copy / "templates")
    errors = package_skill.structural_checks(skill_copy)
    assert any("templates" in e for e in errors)


def test_package_set_excludes_dev_side_files(skill_copy: Path) -> None:
    (skill_copy / "analyzers" / "__pycache__").mkdir(exist_ok=True)
    (skill_copy / "analyzers" / "__pycache__" / "drift.cpython-312.pyc").write_bytes(
        b""
    )
    rels = [
        p.relative_to(skill_copy).as_posix()
        for p in package_skill.collect_canon_files(skill_copy)
    ]
    assert all("__pycache__" not in rel and not rel.endswith(".pyc") for rel in rels)


def test_archive_layout(skill_copy: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "dist"
    archive_path, _manifest = package_skill.build_archive(
        skill_copy, out_dir, epoch=0
    )
    with tarfile.open(archive_path, "r:gz") as tar:
        names = sorted(tar.getnames())
    assert "scaffold/SKILL.md" in names
    assert "scaffold/scaffold.profile.schema.yaml" in names
    assert "scaffold/analyzers/scan.py" in names
    assert "scaffold/generators/render.py" in names
    assert "scaffold/MANIFEST.txt" in names
    assert any(n == "scaffold/templates/agents-md.j2" for n in names)
    assert not any(n.startswith("scaffold/tests/") for n in names)


def test_archive_members_normalized(skill_copy: Path, tmp_path: Path) -> None:
    """Every member: mtime=epoch, uid/gid 0, empty owner, fixed modes."""
    epoch = 1700000000
    archive_path, _ = package_skill.build_archive(skill_copy, tmp_path, epoch=epoch)
    with tarfile.open(archive_path, "r:gz") as tar:
        for member in tar.getmembers():
            assert member.mtime == epoch
            assert member.uid == member.gid == 0
            assert member.uname == member.gname == ""
            if member.isdir():
                assert member.mode == package_skill.DIR_MODE
            else:
                assert member.mode == package_skill.FILE_MODE


def test_rebuild_is_byte_identical(skill_copy: Path, tmp_path: Path) -> None:
    out1, out2 = tmp_path / "d1", tmp_path / "d2"
    package_skill.build_archive(skill_copy, out1, epoch=42)
    package_skill.build_archive(skill_copy, out2, epoch=42)
    assert _sha256(out1 / "scaffold.tar.gz") == _sha256(out2 / "scaffold.tar.gz")
    assert (out1 / "scaffold.manifest.json").read_bytes() == (
        out2 / "scaffold.manifest.json"
    ).read_bytes()


def test_epoch_is_honored(skill_copy: Path, tmp_path: Path) -> None:
    """Different SOURCE_DATE_EPOCH -> different member mtimes (and bytes)."""
    out1, out2 = tmp_path / "e1", tmp_path / "e2"
    package_skill.build_archive(skill_copy, out1, epoch=0)
    package_skill.build_archive(skill_copy, out2, epoch=1700000000)
    assert _sha256(out1 / "scaffold.tar.gz") != _sha256(out2 / "scaffold.tar.gz")


def test_manifest_matches_archive(skill_copy: Path, tmp_path: Path) -> None:
    import json

    out_dir = tmp_path / "dist"
    archive_path, manifest_path = package_skill.build_archive(
        skill_copy, out_dir, epoch=7
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["archive"] == "scaffold.tar.gz"
    assert manifest["archive_sha256"] == _sha256(archive_path)
    assert manifest["source_date_epoch"] == 7
    with tarfile.open(archive_path, "r:gz") as tar:
        members = {m.name: m for m in tar.getmembers() if m.isfile()}
        payload = {
            entry["path"]: tar.extractfile(members[entry["path"]]).read()
            for entry in manifest["files"]
        }
    for name, data in payload.items():
        assert hashlib.sha256(data).hexdigest() == next(
            e["sha256"] for e in manifest["files"] if e["path"] == name
        )


def test_embedded_manifest_covers_canon(skill_copy: Path, tmp_path: Path) -> None:
    archive_path, _ = package_skill.build_archive(skill_copy, tmp_path, epoch=0)
    with tarfile.open(archive_path, "r:gz") as tar:
        embedded = tar.extractfile("scaffold/MANIFEST.txt").read().decode("utf-8")
    for rel in ("SKILL.md", "scaffold.profile.schema.yaml", "analyzers/scan.py"):
        assert f"  scaffold/{rel}" in embedded


def test_build_refuses_broken_skill(skill_copy: Path, tmp_path: Path) -> None:
    (skill_copy / "scaffold.profile.schema.yaml").unlink()
    with pytest.raises(RuntimeError, match="structural checks failed"):
        package_skill.build_archive(skill_copy, tmp_path, epoch=0)


def test_build_refuses_dev_side_file(skill_copy: Path, tmp_path: Path) -> None:
    """Regression (review round 1): a planted dev-side file must abort the
    build with a non-zero path — no archive may be produced."""
    leak = skill_copy / "templates" / "tests"
    leak.mkdir()
    (leak / "leak.j2").write_text("{{ leaked }}", encoding="utf-8")
    out_dir = tmp_path / "dist"
    with pytest.raises(RuntimeError, match="dev-side file in package set"):
        package_skill.build_archive(skill_copy, out_dir, epoch=0)
    assert not (out_dir / "scaffold.tar.gz").exists()


def test_forbidden_parts_do_not_substring_match(skill_copy: Path) -> None:
    """Regression (review round 1): marker check matches path components,
    not substrings — latests/foo.j2 is a legitimate package member."""
    latests = skill_copy / "templates" / "latests"
    latests.mkdir()
    (latests / "foo.j2").write_text("ok", encoding="utf-8")
    assert package_skill.structural_checks(skill_copy) == []


def test_real_skill_root_packageable_and_dist_untouched() -> None:
    """The committed canon itself passes --check (build artifacts land in
    gitignored dist/ and are asserted absent before/after the dry check)."""
    dist = SKILL_ROOT / "dist"
    before = sorted(p.name for p in dist.iterdir()) if dist.is_dir() else []
    assert package_skill.structural_checks(SKILL_ROOT) == []
    after = sorted(p.name for p in dist.iterdir()) if dist.is_dir() else []
    assert before == after


def test_source_date_epoch_env_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "123")
    assert package_skill.source_date_epoch() == 123
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "not-a-number")
    assert package_skill.source_date_epoch() == 0
    monkeypatch.delenv("SOURCE_DATE_EPOCH")
    assert package_skill.source_date_epoch() == 0
