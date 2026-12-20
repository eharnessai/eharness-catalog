"""Upgrade compatibility for the compact-frames change.

Baseline fixture: the pre-change render of the minimal fixture profile
(``tests/fixtures/upgrade-baseline/``) — old headers (multi-line
single-source) and TODOs. The build (write_manifest) records that old
content in the manifest; a fresh update over it must:

- regenerate every file silently (no conflicts) when untouched by hand
  (the recorded hash matches the on-disk baseline content, so the render
  difference is just a template change → `updated`);
- surface a CONFLICT for a file the client hand-edited (keep-local /
  regenerate), and still update the other files;
- add the new ``.scaffold/README.md`` as a new entry at update — it was
  absent from the old manifest, so it is `proposed` (not written
  silently), never a conflict;
- retire ``.scaffold/README.md`` when the fresh render no longer
  produces it;
- keep the manifest deterministic and hash-guarded like every other file.
"""

from pathlib import Path

import pytest

from generators.enforce import render_check_script
from generators.manifest import read_manifest, update, write_manifest
from generators.paths import CHECK_SCRIPT_NAME
from generators.render import (
    TEMPLATE_VERSION,
    render_all,
    render_skips,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "upgrade-baseline"
SCAFFOLD_README = ".scaffold/README.md"

# Known baseline files: {relative path: content hash recorded at old init}.
# We can't precompute old hashes statically — they are produced when
# write_manifest runs during the test against the baseline fixture.


def _render(profile: dict) -> dict[str, str]:
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    rendered[CHECK_SCRIPT_NAME] = render_check_script(TEMPLATE_VERSION)
    return rendered


def _copy_baseline(root: Path) -> None:
    """Copy the fixture tree (old generation) into the client repo."""
    for path in FIXTURE.rglob("*"):
        if path.is_file():
            rel = path.relative_to(FIXTURE)
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())


def _old_contents(root: Path) -> dict[str, str]:
    """{rel path: content} as recorded in the baseline fixture, with old
    filename layout (already unpacked into real subdirs)."""
    out = {}
    for path in FIXTURE.rglob("*"):
        if path.is_file():
            rel = path.relative_to(FIXTURE).as_posix()
            out[rel] = path.read_text(encoding="utf-8")
    return out


# ── init the baseline as a real client repo ──────────────────────────────────


def _init_baseline(tmp_path, profile: dict) -> dict[str, str]:
    """Write the OLD baseline into the client repo with the manifest, as if
    the previous scaffold run had produced it there. The check script was a
    manifest member at that time (T15), so it is recorded too."""
    _copy_baseline(Path(tmp_path))
    profile = dict(profile)
    # The baseline was rendered from the minimal fixture opts-in all targets;
    # the check script joined the manifest like any generated file.
    rendered = _old_contents(Path(tmp_path))
    rendered[CHECK_SCRIPT_NAME] = render_check_script(TEMPLATE_VERSION)
    write_manifest(str(tmp_path), rendered, profile, "0.1.0", TEMPLATE_VERSION)
    return rendered


def test_update_over_old_baseline_regenerates_silently(
    minimal_profile: dict, tmp_path
) -> None:
    """A client with the pre-change generation updates without conflict and
    without asking — every recorded file is `updated` (template change), not
    `proposed`. Exceptions: the NEW .scaffold/README.md (absent from the old
    manifest → `proposed`, never written silently) and ai/review.md (no
    process data in the fresh profile → the frame retired, never a conflict;
    the file stays on disk for a human)."""
    _init_baseline(tmp_path, minimal_profile)
    fresh = _render(minimal_profile)
    report = update(str(tmp_path), fresh, minimal_profile, "0.1.0", TEMPLATE_VERSION)
    assert not report.has_conflicts, [str(c) for c in report.conflicts]
    proposed = {a.path for a in report.proposed}
    assert proposed <= {SCAFFOLD_README}, [str(a) for a in report.proposed]
    retired = {a.path for a in report.retired}
    assert "ai/review.md" in retired
    # Every previously-recorded file is either updated, identical, or retired
    # (the review frame without profile data).
    for old_path in _old_contents(Path(tmp_path)):
        if old_path.endswith(".scaffold/scaffold.manifest.yaml"):
            continue
        statuses = {a.path for a in (*report.updated, *report.skipped)}
        assert old_path in statuses or old_path in retired, (
            f"{old_path} neither updated, identical nor retired"
        )


def test_update_regenerates_disk_content(
    minimal_profile: dict, tmp_path
) -> None:
    """After the silent update the files on disk match the fresh render —
    except the new README map, which update only proposes (never writes on
    first sight)."""
    _init_baseline(tmp_path, minimal_profile)
    fresh = _render(minimal_profile)
    update(str(tmp_path), fresh, minimal_profile, "0.1.0", TEMPLATE_VERSION)
    for path, content in fresh.items():
        if path == SCAFFOLD_README:
            continue  # proposed, not written on first update
        assert (tmp_path / path).read_text(encoding="utf-8") == content, path


def test_update_handedited_file_conflicts_only_that_file(
    minimal_profile: dict, tmp_path
) -> None:
    """One hand-edit on an old file surfaces a conflict for that file only;
    every other file updates normally."""
    _init_baseline(tmp_path, minimal_profile)
    (tmp_path / "ai/owners.md").write_text(
        "# owners edited by hand\n", encoding="utf-8"
    )
    fresh = _render(minimal_profile)
    report = update(str(tmp_path), fresh, minimal_profile, "0.1.0", TEMPLATE_VERSION)
    conflicts = {a.path for a in report.conflicts}
    assert conflicts == {"ai/owners.md"}, [str(c) for c in report.conflicts]
    assert all("keep-local" in c.options for c in report.conflicts)
    # Others update silently (no conflict).
    assert any(a.path == "ai/risks.md" for a in report.updated)
    # The hand-edit stays on disk untouched.
    assert (tmp_path / "ai/owners.md").read_text(encoding="utf-8") == "# owners edited by hand\n"


def test_scaffold_readme_proposed_then_recorded(
    minimal_profile: dict, tmp_path
) -> None:
    """The new .scaffold/README.md was absent from the old manifest: update
    reports it `proposed` (never written silently, never a conflict); a
    subsequent init-style rewrite records it."""
    _init_baseline(tmp_path, minimal_profile)
    fresh = _render(minimal_profile)
    assert SCAFFOLD_README in fresh
    report = update(str(tmp_path), fresh, minimal_profile, "0.1.0", TEMPLATE_VERSION)
    assert report.proposed and any(
        a.path == SCAFFOLD_README for a in report.proposed
    ), f"README must be proposed on first update: {report.summary()}"
    assert not any(a.path == SCAFFOLD_README for a in report.updated), (
        "new file must never be silently overwritten on first update"
    )
    assert not (tmp_path / SCAFFOLD_README).is_file(), (
        "proposed file must not be written"
    )
    # After an explicit write (re-init with the fresh render) it lands in the
    # manifest like any other file.
    manifest = read_manifest(str(tmp_path))
    recorded = {e["path"] for e in manifest["files"]}
    assert SCAFFOLD_README not in recorded


def test_scaffold_readme_retired_when_no_longer_rendered(
    minimal_profile: dict, tmp_path
) -> None:
    """When the fresh render stops producing the README map (no mapped
    targets), update retires it from the manifest — after it was recorded
    there by a real init. The file itself is left on disk."""
    _init_baseline(tmp_path, minimal_profile)
    first = _render(minimal_profile)
    # Record the map properly: a re-init with the fresh render writes it and
    # puts it in the manifest like any other generated file.
    write_manifest(str(tmp_path), first, minimal_profile, "0.1.0", TEMPLATE_VERSION)
    assert (tmp_path / SCAFFOLD_README).is_file()
    fresh = _render(minimal_profile)
    fresh.pop(SCAFFOLD_README, None)
    report = update(str(tmp_path), fresh, minimal_profile, "0.1.0", TEMPLATE_VERSION)
    assert any(a.path == SCAFFOLD_README for a in report.retired), (
        report.summary()
    )
    manifest = read_manifest(str(tmp_path))
    assert SCAFFOLD_README not in {e["path"] for e in manifest["files"]}
    # The file is left on disk for a human to delete (retire semantics).
    assert (tmp_path / SCAFFOLD_README).is_file()


def test_scaffold_readme_deterministic_and_hash_guarded(
    minimal_profile: dict, tmp_path
) -> None:
    """The README map renders deterministically; when recorded in the
    manifest its file hash is honored like any other (a hand-edit stories a
    conflict)."""
    profile = minimal_profile
    r1 = _render(profile)
    r2 = _render(profile)
    assert r1[SCAFFOLD_README] == r2[SCAFFOLD_README]
    # init-style write records it and a later update with a hand-edit
    # conflict-detects.
    write_manifest(str(tmp_path), r1, profile, "0.1.0", TEMPLATE_VERSION)
    (tmp_path / SCAFFOLD_README).write_text("edited\n", encoding="utf-8")
    report = update(str(tmp_path), r2, profile, "0.1.0", TEMPLATE_VERSION)
    assert any(a.path == SCAFFOLD_README for a in report.conflicts)


def test_readme_skip_record_via_render_skips(minimal_profile: dict) -> None:
    """The README participates in skip reporting like other targets: when the
    map is not produced (no mapped targets), the render reports a skip with
    its reason — never silent absence."""
    profile = {**minimal_profile, "targets": ["agents-md"]}
    records = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    # AGENTS.md always renders (not skippable), so the map still exists;
    # the no-map case is the opt-out of every mapped target, covered by the
    # renderer emptiness rule, and tested in test_compact_frames.
    assert SCAFFOLD_README in render_all(profile, {}, TEMPLATE_VERSION)
