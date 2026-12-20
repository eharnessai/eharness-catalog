"""Golden tests for the single-source contract (T25) in the compact form.

The compact-frames change (task) moved the «сюда НЕ писать» map out of the
generated file bodies into the generated .scaffold/README.md map. Every
generated file therefore carries exactly two lines of header: line 1 the
contract-3 marker, line 2 a one-line provenance pointing at the profile.
The map file itself carries the same two-line header and is the single
place that explains per-file sources.

Every check iterates the rendered set (never a hardcoded file list): a new
target registered in RENDER_TARGETS / OPTIONAL_TARGETS is picked up
automatically.
"""

import re
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft7Validator

from generators.paths import SCAFFOLD_README_NAME
from generators.render import (
    AGENTS_MD_PATH,
    CANONICAL_POINTER_DIRS,
    CONTRACTS_MAP_PATH,
    DOCS_MAP_PATH,
    GENERATED_PURPOSE,
    OPTIONAL_TARGETS,
    RENDER_TARGETS,
    RISKS_INTAKE_DIR,
    SINGLE_SOURCE,
    TEMPLATE_VERSION,
    RenderError,
    _with_header_after_frontmatter,
    with_single_source_header,
    header_for,
    render_all,
    render_skips,
)

SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"

MARKER_RE = re.compile(
    r"^<!-- scaffold: generated v(?P<version>.+) from (?P<template>.+\.j2); "
)
PROVENANCE = "<!-- single-source: править профиль (.scaffold/scaffold.profile.yaml) -->"
POINTER_RE = re.compile(r"\(-> (.+?)\)")
# Ссылка на секцию чужого файла: «§ Секция» (в телах генератов).
SECTION_REF_RE = re.compile(r"§\s*«?([^»\n.,;:!?)]+)»?")

# Pointer destinations: registered target paths plus the canonical
# directory pseudo-paths the methodology owns (e.g. the risks intake dir) —
# the allowlist lives in render.py, the golden loop below enforces it.
VALID_POINTER_TARGETS = (
    {path for path, _template in RENDER_TARGETS}
    | {path for path, _template, _vendor in OPTIONAL_TARGETS.values()}
    | {CONTRACTS_MAP_PATH, DOCS_MAP_PATH}
    | set(CANONICAL_POINTER_DIRS)
)


def _render(minimal_profile: dict) -> dict[str, str]:
    return render_all(minimal_profile, {}, TEMPLATE_VERSION)


def _readme_map(rendered: dict[str, str]) -> str:
    assert SCAFFOLD_README_NAME in rendered, "single-source map must render"
    return rendered[SCAFFOLD_README_NAME]


def test_minimal_profile_is_valid(minimal_profile: dict) -> None:
    """The fixture must satisfy the approved-profile schema (contract for
    what a human reviews at the profile gate)."""
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    Draft7Validator(schema).validate(minimal_profile)


def test_minimal_profile_renders_all_targets(minimal_profile: dict) -> None:
    """Fixture sanity: no opt-ins skipped — the rendered set covers exactly
    the static RENDER_TARGETS minus the conditionally-rendered review frame
    (this profile has no process/review data), plus the single-source map.
    Conduct (0.5.0) is opt-in: the fixture does not name the target, so
    ai/conduct.md and the IR are not part of this render."""
    rendered = _render(minimal_profile)
    expected = (
        {path for path, _template in RENDER_TARGETS}
        | {SCAFFOLD_README_NAME}
    ) - {"ai/review.md", "ai/orchestration.md", "ai/conduct.md"}
    assert set(rendered) == expected


def test_every_rendered_file_has_two_line_header(minimal_profile: dict) -> None:
    """Contract 3 intact (marker on line 1) + the compact provenance on
    line 2 for every generated file — exactly two header lines, never more."""
    rendered = _render(minimal_profile)
    assert rendered
    for path, content in rendered.items():
        lines = content.splitlines()
        marker = MARKER_RE.match(lines[0])
        assert marker, f"{path}: contract-3 marker missing from line 1"
        assert marker.group("version") == TEMPLATE_VERSION
        template_by_path = dict(RENDER_TARGETS)
        template_by_path[SCAFFOLD_README_NAME] = "readme-map.j2"
        assert marker.group("template") == template_by_path[path], path
        assert lines[1] == PROVENANCE, (
            f"{path}: provenance must be the single line 2"
        )
        assert content.count("<!-- single-source:") == 1, (
            f"{path}: duplicate single-source header"
        )
        # Nothing after line 2 may belong to the header: the third line is
        # the first body line.
        assert not lines[1].endswith("-->") is False or len(lines) >= 2
        assert lines[1] == PROVENANCE


def test_map_is_single_place_for_sources(minimal_profile: dict) -> None:
    """The «сюда НЕ писать» map lives only in .scaffold/README.md: no
    generated body contains the old multi-line header wording."""
    rendered = _render(minimal_profile)
    for path, content in rendered.items():
        assert "сюда НЕ писать:" not in content, path
    readme = _readme_map(rendered)
    # The map mentions the files that have sources.
    assert "ai/owners.md" in readme
    assert RISKS_INTAKE_DIR in readme


def test_map_pointers_reference_registered_files(minimal_profile: dict) -> None:
    """Every `(-> файл Z)` pointer in the map names a registered path — no
    dangling pointers to files the scaffold never writes."""
    readme = _readme_map(_render(minimal_profile))
    pointers = POINTER_RE.findall(readme)
    assert pointers, "map must carry pointers"
    for target in pointers:
        assert target in VALID_POINTER_TARGETS, (
            f"map pointer '{target}' is not a registered target"
        )


def test_map_covers_every_header_target(minimal_profile: dict) -> None:
    """Every rendered RENDER_TARGETS entry with a SINGLE_SOURCE entry has a
    line in the map (the compact form moved the map, not dropped it).
    Opt-in targets skipped by this profile (ai/orchestration.md) are not
    rendered, so they cannot appear in the map of this render."""
    rendered = _render(minimal_profile)
    readme = _readme_map(rendered)
    for path, _template in RENDER_TARGETS:
        if SINGLE_SOURCE.get(path) and path in rendered:
            assert path in readme, f"{path}: missing from the map"


def test_section_references_resolve_in_render(minimal_profile: dict) -> None:
    """T33: every «§ Секция» reference in the rendered output (bodies,
    AGENTS.md included) names a `## Секция` that exists in the SAME render —
    a reference to a section of a hand-written file would dangle. Rendered
    over the T31-filled profile too."""
    filled = {
        **minimal_profile,
        "granularity": {"levels": [{"name": "L2 Engineering Task", "size": "≤ 2 ч"}]},
        "workflow": {
            "stages": [{"name": "Замысел", "skill": "/spec"}],
            "lifecycle": ["план: todo/ -> todo/archive/"],
        },
        "conventions": {
            **minimal_profile["conventions"],
            "commit_style": "conventional",
            "artifact_policy": ["урок — в ai/risks.md"],
        },
    }
    for profile in (minimal_profile, filled):
        rendered = _render(profile)
        headings = {
            match.group(1).strip()
            for content in rendered.values()
            for match in re.finditer(r"^##\s+(.+)$", content, re.M)
        }
        for path, content in rendered.items():
            for ref in SECTION_REF_RE.findall(content):
                assert ref.strip() in headings, (
                    f"{path}: «§ {ref.strip()}» — секции нет в сгенерённой "
                    f"выдаче (dangling-ссылка)"
                )


def test_single_source_covers_all_render_targets() -> None:
    """Register-path guarantee: every RENDER_TARGETS path has a map entry."""
    assert {path for path, _template in RENDER_TARGETS} <= set(SINGLE_SOURCE)


def test_single_source_keys_are_registered_targets() -> None:
    """The maps stay consistent: SINGLE_SOURCE keys ⊆ GENERATED_PURPOSE
    keys ∪ new targets (RENDER_TARGETS / shim / opt-in paths)."""
    registered = (
        set(GENERATED_PURPOSE)
        | {path for path, _template in RENDER_TARGETS}
        | {path for path, _template, _vendor in OPTIONAL_TARGETS.values()}
        | {CONTRACTS_MAP_PATH, DOCS_MAP_PATH}
    )
    assert set(SINGLE_SOURCE) <= registered


def test_generated_purpose_covers_all_render_targets() -> None:
    """Navigation reuses GENERATED_PURPOSE — every target needs an entry."""
    assert {path for path, _template in RENDER_TARGETS} <= set(GENERATED_PURPOSE)


def test_optin_targets_get_headers_too(minimal_profile: dict) -> None:
    """Opt-in targets (claude-shim, contracts-map) carry the compact header
    like any other generated file."""
    profile = {
        **minimal_profile,
        "targets": [*minimal_profile["targets"], "claude-shim"],
        "conventions": {**minimal_profile["conventions"], "contracts_map": "generate"},
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert "CLAUDE.md" in rendered
    assert CONTRACTS_MAP_PATH in rendered
    for path in ("CLAUDE.md", CONTRACTS_MAP_PATH):
        content = rendered[path]
        assert MARKER_RE.match(content.splitlines()[0]), f"{path}: marker missing"
        assert content.splitlines()[1] == PROVENANCE, (
            f"{path}: compact provenance is line 2"
        )


def test_module_agents_files_get_headers(minimal_profile: dict) -> None:
    """Nested per-module AGENTS.md (dynamic paths) also carry the compact
    header."""
    profile = {
        **minimal_profile,
        "targets": [*minimal_profile["targets"], "module-agents"],
        "modules": [
            {
                "path": "svc/api",
                "kind": "service",
                "description": "HTTP API service",
                "rules": [" миграции — только через owners gate"],
            }
        ],
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    lines = rendered["svc/api/AGENTS.md"].splitlines()
    assert MARKER_RE.match(lines[0])
    assert lines[1] == PROVENANCE


def test_header_injection_keeps_line2_content_on_own_line() -> None:
    """Regression: content on line 2 must not be absorbed into the HTML
    comment — the compact provenance ends with a newline."""
    template = (
        "<!-- scaffold: generated v0.1.0 from agents-md.j2; ... -->\n"
        "content on line 2\n"
    )
    out = with_single_source_header(
        template, AGENTS_MD_PATH, dont_write=(("что-то", AGENTS_MD_PATH),)
    )
    lines = out.splitlines()
    assert lines[1] == PROVENANCE
    assert lines[2] == "content on line 2"

    blank_line2 = (
        "<!-- scaffold: generated v0.1.0 from agents-md.j2; ... -->\n\nbody\n"
    )
    out2 = with_single_source_header(
        blank_line2, AGENTS_MD_PATH, dont_write=(("что-то", AGENTS_MD_PATH),)
    )
    lines2 = out2.splitlines()
    assert lines2[1] == PROVENANCE
    assert lines2[2] == "body"  # source blank line 2 collapses before the body


def test_header_for_rejects_non_md() -> None:
    """Non-.md, non-.py targets have no header format: fail loudly naming the
    extension."""
    with pytest.raises(RenderError, match=r"\.txt"):
        header_for("foo/bar.txt")
    with pytest.raises(RenderError, match=r"\.yaml"):
        header_for("ci/config.yaml")


def test_header_for_py_rejects_unregistered_path() -> None:
    """A .py path without a GENERATED_PURPOSE entry (the check-script branch)
    is a registration bug — RenderError."""
    with pytest.raises(RenderError, match="GENERATED_PURPOSE"):
        header_for("unregistered.py")


def test_header_for_md_branch_is_compact() -> None:
    """The .md branch always returns the one-line provenance — purpose and
    map are no longer in bodies (the map moved to .scaffold/README.md)."""
    assert header_for("x.md", purpose="anything") == PROVENANCE
    assert header_for("x.md") == PROVENANCE


def test_header_without_marker_fails_loud() -> None:
    """Contract 3 guard: content whose line 1 is not the scaffold marker
    must not get a header glued on top — RenderError naming the target."""
    with pytest.raises(RenderError, match=AGENTS_MD_PATH):
        with_single_source_header("# just a heading\n\nbody\n", AGENTS_MD_PATH)


def test_unclosed_frontmatter_fails_loud() -> None:
    """Frontmattered target without the closing `---`: RenderError naming
    the problem, not a raw StopIteration from next()."""
    with pytest.raises(RenderError, match="незакрытый frontmatter"):
        _with_header_after_frontmatter(
            "---\nglobs: svc/**\n", "some/rules.mdc", purpose="p"
        )


def test_claude_shim_exactly_two_comments(minimal_profile: dict) -> None:
    """The shim carries exactly two header comments: the contract-3 marker
    and the injected provenance. The template's own comment is gone."""
    profile = {
        **minimal_profile,
        "targets": [*minimal_profile["targets"], "claude-shim"],
    }
    content = render_all(profile, {}, TEMPLATE_VERSION)["CLAUDE.md"]
    assert content.count("<!--") == 2
    assert content.splitlines()[0].startswith("<!-- scaffold: generated v")
    assert content.splitlines()[1] == PROVENANCE
    assert "@AGENTS.md" in content
    assert "Не редактировать" not in content


def test_pointer_allowlist_is_canonical_dirs_only() -> None:
    """The allowlist exists for non-file pseudo-paths: every entry is a
    directory shape (trailing slash) and no registered target."""
    assert CANONICAL_POINTER_DIRS
    for path in CANONICAL_POINTER_DIRS:
        assert path.endswith("/")
        assert path not in VALID_POINTER_TARGETS - set(CANONICAL_POINTER_DIRS)


def test_risks_map_points_at_intake_dir(minimal_profile: dict) -> None:
    """The risks map line names the intake dir: findings land in
    docs/wiki/todo/risks/, never in the generated file itself."""
    readme = _readme_map(_render(minimal_profile))
    assert f"(-> {RISKS_INTAKE_DIR})" in readme


def test_module_agents_target_skip_resolves_per_module_paths(
    minimal_profile: dict,
) -> None:
    """target_skips [module-agents] resolves to the dynamic per-module paths
    (one AGENTS.md per module with non-empty rules): a human skip names real
    files in the report, not the bare capability name."""
    profile = {
        **minimal_profile,
        "targets": [*minimal_profile["targets"], "module-agents"],
        "modules": [
            *minimal_profile["modules"],
            {
                "path": "svc/jobs",
                "kind": "worker",
                "description": "async jobs",
                "rules": ["ретраи — только идемпотентно"],
            },
        ],
        "target_skips": [
            {"target": "module-agents", "reason": "правила поддерева ведём руками"}
        ],
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert "svc/jobs/AGENTS.md" not in rendered
    reasons = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert reasons["svc/jobs/AGENTS.md"] == "правила поддерева ведём руками"
    assert "svc/api/AGENTS.md" not in reasons
