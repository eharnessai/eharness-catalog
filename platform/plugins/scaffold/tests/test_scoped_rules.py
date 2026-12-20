"""Tests for the scoped-rules targets (T16): cursor-rules and
copilot-instructions — forbidden_zones + module boundaries compiled into
`.cursor/rules/scaffold.mdc` (globs frontmatter) and
`.github/instructions/scaffold.instructions.md` (applyTo frontmatter),
one file per system, opt-in via profile `targets`.

Golden checks use the minimal fixture (module svc/api inside the
forbidden zone vendor): globs exactly `svc/api/**, vendor/**`, boundary
and zone lists from the profile, nothing else.
"""

import pytest

from conftest import ADAPTER_VERSION

from generators.manifest import read_manifest, update, write_manifest
from generators.profile_loader import save_profile
from generators.render import (
    CURSOR_RULES_PATH,
    COPILOT_INSTRUCTIONS_PATH,
    OPTIONAL_TARGETS,
    TEMPLATE_VERSION,
    RenderError,
    header_for,
    render_all,
    render_skips,
)


EMPTY_GLOBS_REASON = "globs пусты"

EXPECTED_GLOBS = "svc/api/**, vendor/**"


def _optin_profile(minimal_profile: dict, *targets: str) -> dict:
    return {**minimal_profile, "targets": [*minimal_profile["targets"], *targets]}


def _lines(content: str) -> list[str]:
    return content.splitlines()


def _frontmatter_end(lines: list[str]) -> int:
    """Index of the closing `---` line (vendor frontmatter parsers require
    `---` on line 1, so the golden shape is: frontmatter, marker, header)."""
    assert lines[0] == "---"
    return next(i for i in range(1, len(lines)) if lines[i] == "---")


def _assert_marker_and_header(path: str, content: str, rendered: dict) -> None:
    lines = _lines(content)
    end = _frontmatter_end(lines)
    assert lines[end + 1].startswith(
        f"<!-- scaffold: generated v{TEMPLATE_VERSION} from"
    ), f"{path}: marker not on the first line after frontmatter"
    assert lines[end + 2].startswith("<!-- single-source: править профиль"), (
        f"{path}: compact provenance not right after the marker"
    )
    # The module-map pointer moved to the single-source map file.
    readme = rendered[".scaffold/README.md"]
    assert "(-> ai/module-index.md)" in readme


# ── Golden renders (globs from the profile fixture) ──────────────────────────


def test_cursor_rules_golden(minimal_profile: dict) -> None:
    profile = _optin_profile(minimal_profile, "cursor-rules")
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert CURSOR_RULES_PATH in rendered
    content = rendered[CURSOR_RULES_PATH]
    lines = _lines(content)
    end = _frontmatter_end(lines)
    # Frontmatter exactly per the controller ruling, globs from the profile.
    assert lines[1] == (
        "description: Scoped agent rules (minimal-client): boundaries "
        "and forbidden zones"
    )
    assert lines[2] == f"globs: {EXPECTED_GLOBS}"
    assert lines[3] == "alwaysApply: false"
    assert lines[4] == "---"
    _assert_marker_and_header(CURSOR_RULES_PATH, content, rendered)
    body = "\n".join(lines[end + 3 :])
    assert "- `vendor` — do-not-edit" in body  # forbidden zone: path + rule
    # svc/api sits outside every zone — no boundary line for it (default "-"
    # is inferable noise), and the section itself is dropped when empty.
    assert "## Module boundaries" not in body
    assert "- `svc/api`" not in body


def test_copilot_instructions_golden(minimal_profile: dict) -> None:
    profile = _optin_profile(minimal_profile, "copilot-instructions")
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert COPILOT_INSTRUCTIONS_PATH in rendered
    content = rendered[COPILOT_INSTRUCTIONS_PATH]
    lines = _lines(content)
    end = _frontmatter_end(lines)
    assert lines[1] == f'applyTo: "{EXPECTED_GLOBS}"'
    assert lines[2] == "---"
    _assert_marker_and_header(COPILOT_INSTRUCTIONS_PATH, content, rendered)
    body = "\n".join(lines[end + 3 :])
    assert "- `vendor` — do-not-edit" in body
    assert "## Module boundaries" not in body


def test_boundary_section_lists_overlapping_module(minimal_profile: dict) -> None:
    """A module inside a forbidden zone gets a `path — boundary` line
    (compact list, not a table — globs are long)."""
    profile = _optin_profile(minimal_profile, "cursor-rules")
    profile = {
        **profile,
        "modules": [
            *profile["modules"],
            {"path": "vendor/cli", "kind": "cli", "description": "vendor helper"},
        ],
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    body = rendered[CURSOR_RULES_PATH]
    assert "## Module boundaries" in body
    assert "- `vendor/cli` — forbidden (do-not-edit)" in body


def test_scoped_rules_are_deterministic(minimal_profile: dict) -> None:
    profile = _optin_profile(minimal_profile, "cursor-rules", "copilot-instructions")
    first = render_all(profile, {}, TEMPLATE_VERSION)
    second = render_all(profile, {}, TEMPLATE_VERSION)
    assert first[CURSOR_RULES_PATH] == second[CURSOR_RULES_PATH]
    assert first[COPILOT_INSTRUCTIONS_PATH] == second[COPILOT_INSTRUCTIONS_PATH]


# ── Opt-in / skips ───────────────────────────────────────────────────────────


def test_absent_without_optin(minimal_profile: dict) -> None:
    """No opt-in — the files do not render and leave no skip records
    (same semantics as claude-shim)."""
    rendered = render_all(minimal_profile, {}, TEMPLATE_VERSION)
    assert CURSOR_RULES_PATH not in rendered
    assert COPILOT_INSTRUCTIONS_PATH not in rendered
    skip_paths = {rec["path"] for rec in render_skips(minimal_profile)}
    assert CURSOR_RULES_PATH not in skip_paths
    assert COPILOT_INSTRUCTIONS_PATH not in skip_paths


def test_target_skips_removes_scoped_rules(minimal_profile: dict) -> None:
    profile = _optin_profile(minimal_profile, "cursor-rules")
    profile = {
        **profile,
        "target_skips": [{"target": "cursor-rules", "reason": "руками ведём"}],
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert CURSOR_RULES_PATH not in rendered
    reasons = {
        rec["path"]: rec["reason"] for rec in render_skips(profile)
    }
    assert reasons[CURSOR_RULES_PATH] == "руками ведём"


def test_empty_globs_skipped_with_reason(minimal_profile: dict) -> None:
    """Controller ruling: neither modules nor forbidden zones — render a
    skip record, never a rule file with empty (or catch-all) globs."""
    profile = _optin_profile(minimal_profile, "cursor-rules", "copilot-instructions")
    profile = {**profile, "modules": [], "forbidden_zones": []}
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert CURSOR_RULES_PATH not in rendered
    assert COPILOT_INSTRUCTIONS_PATH not in rendered
    reasons = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert EMPTY_GLOBS_REASON in reasons[CURSOR_RULES_PATH]
    assert EMPTY_GLOBS_REASON in reasons[COPILOT_INSTRUCTIONS_PATH]


def test_empty_globs_no_record_without_optin(minimal_profile: dict) -> None:
    profile = {**minimal_profile, "modules": [], "forbidden_zones": []}
    skip_paths = {rec["path"] for rec in render_skips(profile)}
    assert CURSOR_RULES_PATH not in skip_paths
    assert COPILOT_INSTRUCTIONS_PATH not in skip_paths


# ── header_for: .mdc is markdown-family ──────────────────────────────────────


def test_header_for_mdc_uses_md_format() -> None:
    header = header_for(CURSOR_RULES_PATH)
    assert header.startswith("<!-- single-source:")
    assert header.endswith("-->")
    with pytest.raises(RenderError, match=r"\.txt"):
        header_for("foo/bar.txt")


# ── vendor flag matches the template note ────────────────────────────────────


def test_vendor_flag_matches_template_note(minimal_profile: dict) -> None:
    """vendor=True targets (claude-shim) carry the vendor-owned note in
    their marker; scoped rules (vendor=False) do not."""
    for target, (path, _template, vendor) in OPTIONAL_TARGETS.items():
        rendered = render_all(_optin_profile(minimal_profile, target), {}, TEMPLATE_VERSION)
        content = rendered.get(path)
        assert content is not None, f"{target}: opted in but not rendered"
        assert ("vendor-shim" in content) is vendor, (
            f"{target}: vendor flag and template note disagree"
        )


# ── manifest: update regenerates and retires scoped rules ────────────────────


def _client_repo(tmp_path, minimal_profile: dict, *targets: str):
    """A tmp client repo built through the init orchestration
    (save_profile -> render_all -> write_manifest LAST)."""
    root = tmp_path / "client"
    root.mkdir()
    profile = _optin_profile(minimal_profile, *targets)
    save_profile(profile, str(root))
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    return root, profile, rendered


def test_update_retires_scoped_rules_when_dropped(
    tmp_path, minimal_profile: dict
) -> None:
    """The human drops the opt-in from profile targets (the real gate
    decision, not a filtered render dict): render_all + update end-to-end
    retire the rule file from the manifest; the still-opted-in sibling
    stays."""
    root, profile, rendered = _client_repo(
        tmp_path, minimal_profile, "cursor-rules", "copilot-instructions"
    )
    dropped = {
        **profile,
        "targets": [t for t in profile["targets"] if t != "cursor-rules"],
    }
    fresh = render_all(dropped, {}, TEMPLATE_VERSION)
    assert CURSOR_RULES_PATH not in fresh
    assert COPILOT_INSTRUCTIONS_PATH in fresh
    report = update(str(root), fresh, dropped, ADAPTER_VERSION, TEMPLATE_VERSION)
    retired = {action.path for action in report.retired}
    assert CURSOR_RULES_PATH in retired
    manifest_paths = {e["path"] for e in read_manifest(str(root))["files"]}
    assert CURSOR_RULES_PATH not in manifest_paths
    assert COPILOT_INSTRUCTIONS_PATH in manifest_paths
    # Файл не удаляется — решение за человеком.
    assert (root / CURSOR_RULES_PATH).is_file()


def test_update_regenerates_scoped_rules_when_globs_change(
    tmp_path, minimal_profile: dict
) -> None:
    root, profile, rendered = _client_repo(tmp_path, minimal_profile, "cursor-rules")
    grown = {
        **profile,
        "modules": [
            *profile["modules"],
            {"path": "svc/jobs", "kind": "worker", "description": "async jobs"},
        ],
    }
    fresh = render_all(grown, {}, TEMPLATE_VERSION)
    # Profile order: module paths first, then forbidden zones.
    new_globs = "svc/api/**, svc/jobs/**, vendor/**"
    assert f"globs: {new_globs}" in fresh[CURSOR_RULES_PATH]
    report = update(str(root), fresh, grown, ADAPTER_VERSION, TEMPLATE_VERSION)
    updated = {action.path for action in report.updated}
    assert CURSOR_RULES_PATH in updated
    on_disk = (root / CURSOR_RULES_PATH).read_text(encoding="utf-8")
    assert f"globs: {new_globs}" in on_disk
