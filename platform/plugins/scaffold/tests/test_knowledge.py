"""Tests for the knowledge-layer targets (T18): architecture, glossary,
adr-template — opt-in frames a human fills in (system context / terms
table / first ADR record). The generator never invents architecture or
terms: templates carry section skeletons and TODO placeholders, the ADR
form is the only fixed content (methodology, not facts).

adr-template has a per-profile path (slug from meta.name), so it is
rendered by a dedicated block, retired via the manifest template column,
and — following the T10 docs-map precedent — skipped under
conventions.docs_layout == "existing" (the client's docs root is not ours
to create directories in).
"""

from conftest import ADAPTER_VERSION
from generators.manifest import read_manifest, update, write_manifest
from generators.profile_loader import save_profile
from generators.render import (
    ARCHITECTURE_MD_PATH,
    ADR_TEMPLATE,
    DOMAIN_MD_PATH,
    TEMPLATE_VERSION,
    adr_target_path,
    navigation_snippet,
    render_all,
    render_skips,
)


KNOWLEDGE_TARGETS = ("architecture", "glossary", "adr-template")

ADR_PATH = "docs/decisions/ADR-0001-minimal-client.md"


def _optin_profile(minimal_profile: dict, *targets: str) -> dict:
    return {**minimal_profile, "targets": [*minimal_profile["targets"], *targets]}


def _render(minimal_profile: dict, *targets: str) -> dict[str, str]:
    return render_all(
        _optin_profile(minimal_profile, *targets), {}, TEMPLATE_VERSION
    )


def _skips(minimal_profile: dict, *targets: str) -> dict[str, str]:
    profile = _optin_profile(minimal_profile, *targets)
    return {rec["path"]: rec["reason"] for rec in render_skips(profile)}


# ── Golden renders: frame, not content ───────────────────────────────────────


def test_architecture_golden(minimal_profile: dict) -> None:
    content = _render(minimal_profile, "architecture")[ARCHITECTURE_MD_PATH]
    assert content.splitlines()[0].startswith(
        f"<!-- scaffold: generated v{TEMPLATE_VERSION} from architecture.j2"
    )
    assert "## Системный контекст" in content
    assert "## Компоненты и связи" in content
    assert "## Решения" in content
    assert "TODO" not in content
    # No invented architecture: sections are empty frames (no component
    # names, no consumer lists).
    assert "svc/api" not in content


def test_glossary_golden(minimal_profile: dict) -> None:
    content = _render(minimal_profile, "glossary")[DOMAIN_MD_PATH]
    assert content.splitlines()[0].startswith(
        f"<!-- scaffold: generated v{TEMPLATE_VERSION} from glossary.j2"
    )
    assert "| Термин | Определение |" in content
    assert content.count("|  |  |") == 3  # placeholder rows only
    assert "TODO" not in content


def test_adr_golden(minimal_profile: dict) -> None:
    """The ADR is the only non-empty frame: the form is fixed methodology
    (context / decision / consequences / alternatives, status accepted);
    fact slots stay empty (no TODO markers)."""
    content = _render(minimal_profile, "adr-template")[ADR_PATH]
    assert content.splitlines()[0].startswith(
        f"<!-- scaffold: generated v{TEMPLATE_VERSION} from adr-template.j2"
    )
    assert "# ADR-0001: — название решения" in content
    assert "Статус: accepted" in content
    for section in ("## Контекст", "## Решение", "## Последствия", "## Альтернативы"):
        assert section in content
    assert "TODO" not in content


def test_adr_slug_from_meta_name(minimal_profile: dict) -> None:
    profile = _optin_profile(minimal_profile, "adr-template")
    profile = {**profile, "meta": {**profile["meta"], "name": "Minimal Client!"}}
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert "docs/decisions/ADR-0001-minimal-client.md" in rendered


def test_knowledge_frames_are_deterministic(minimal_profile: dict) -> None:
    first = _render(minimal_profile, *KNOWLEDGE_TARGETS)
    second = _render(minimal_profile, *KNOWLEDGE_TARGETS)
    for path in (ARCHITECTURE_MD_PATH, DOMAIN_MD_PATH, ADR_PATH):
        assert first[path] == second[path]


# ── Registration: single-source headers ──────────────────────────────────────


def test_static_frames_carry_single_source_header(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile, "architecture", "glossary")
    lines = rendered[ARCHITECTURE_MD_PATH].splitlines()
    assert lines[1].startswith("<!-- single-source: править профиль")
    lines = rendered[DOMAIN_MD_PATH].splitlines()
    assert lines[1].startswith("<!-- single-source: править профиль")
    # Source pointers moved to the map file.
    readme = rendered[".scaffold/README.md"]
    assert f"(-> ai/module-index.md)" in readme  # architecture pointer
    assert f"(-> {ARCHITECTURE_MD_PATH})" in readme  # glossary pointer


def test_adr_carries_single_source_header(minimal_profile: dict) -> None:
    content = _render(minimal_profile, "adr-template")[ADR_PATH]
    lines = content.splitlines()
    assert lines[1].startswith("<!-- single-source: править профиль")
    # ADR has a per-instance pointer (not in the static SINGLE_SOURCE map);
    # its «сюда не писать» told the decision context lives elsewhere. The
    # compact header no longer carries the pointer — the frame stays
    # self-contained and the pointer lives in the map.
    readme = _render(minimal_profile, "adr-template")[".scaffold/README.md"]
    assert "docs/decisions/" not in readme or ARCHITECTURE_MD_PATH not in readme


# ── Opt-in / skips ───────────────────────────────────────────────────────────


def test_absent_without_optin(minimal_profile: dict) -> None:
    rendered = render_all(minimal_profile, {}, TEMPLATE_VERSION)
    for path in (ARCHITECTURE_MD_PATH, DOMAIN_MD_PATH, ADR_PATH):
        assert path not in rendered
    skips = {rec["path"]: rec["reason"] for rec in render_skips(minimal_profile)}
    for path in (ARCHITECTURE_MD_PATH, DOMAIN_MD_PATH, ADR_PATH):
        assert "опт-ин" in skips[path]


def test_optin_renders_without_skip_record(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile, *KNOWLEDGE_TARGETS)
    for path in (ARCHITECTURE_MD_PATH, DOMAIN_MD_PATH, ADR_PATH):
        assert path in rendered
    skips = _skips(minimal_profile, *KNOWLEDGE_TARGETS)
    for path in (ARCHITECTURE_MD_PATH, DOMAIN_MD_PATH, ADR_PATH):
        assert path not in skips


def test_target_skips_removes_knowledge_frames(minimal_profile: dict) -> None:
    profile = _optin_profile(minimal_profile, *KNOWLEDGE_TARGETS)
    profile = {
        **profile,
        "target_skips": [
            {"target": "adr-template", "reason": "решения ведём в вики"},
        ],
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert ADR_PATH not in rendered
    reasons = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert reasons[ADR_PATH] == "решения ведём в вики"
    # The other two opt-ins are unaffected by an adr-template skip.
    assert ARCHITECTURE_MD_PATH in rendered
    assert DOMAIN_MD_PATH in rendered


def test_adr_skipped_when_docs_layout_existing(minimal_profile: dict) -> None:
    """Controller ruling (T10 precedent): with an existing docs layout the
    client's docs root is not ours — the ADR frame is deferred with a skip
    record; the repo-root frames are not docs and still render."""
    profile = _optin_profile(minimal_profile, *KNOWLEDGE_TARGETS)
    profile = {
        **profile,
        "conventions": {
            **profile["conventions"],
            "docs_layout": "existing",
            "docs_map_path": "docs/wiki/_index.md",
        },
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert ADR_PATH not in rendered
    assert ARCHITECTURE_MD_PATH in rendered
    assert DOMAIN_MD_PATH in rendered
    reasons = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert "existing" in reasons[ADR_PATH]


def test_adr_target_path_fails_loud_without_slug(minimal_profile: dict) -> None:
    from generators.render import RenderError

    profile = {**minimal_profile, "meta": {**minimal_profile["meta"], "name": "!!!"}}
    try:
        adr_target_path(profile)
    except RenderError:
        pass
    else:  # pragma: no cover - assertion backup
        raise AssertionError("expected RenderError for a name without a slug")


def test_skip_records_are_unique_per_path(minimal_profile: dict) -> None:
    """Regression (T18 fix round 1): a duplicated knowledge-skip loop hid
    behind setdefault (identical records, invisible in the report). Assert
    on _record_knowledge_skips output directly: each knowledge
    path recorded exactly once, and a repeated call — the original bug
    shape — must not duplicate records."""
    from generators.render import _record_knowledge_skips

    wanted = set(minimal_profile.get("targets") or [])
    conventions = minimal_profile.get("conventions") or {}
    adr_path = adr_target_path(minimal_profile)
    by_path: dict[str, str] = {}
    for _ in range(2):  # the original bug: the loop ran twice
        _record_knowledge_skips(
            by_path, minimal_profile, wanted, conventions, adr_path
        )
    records = render_skips(minimal_profile)
    paths = [rec["path"] for rec in records]
    assert len(paths) == len(set(paths))
    for path in (ARCHITECTURE_MD_PATH, DOMAIN_MD_PATH, adr_path):
        assert paths.count(path) == 1
        assert sum(1 for key in by_path if key == path) == 1


def test_navigation_snippet_tolerates_unsluggable_name(minimal_profile: dict) -> None:
    """Navigation is built from the profile alone and must stay usable for
    every valid profile: an adr-template opt-in with a name that yields no
    slug drops the ADR link (the render fails loud elsewhere) instead of
    crashing the snippet."""
    profile = _optin_profile(minimal_profile, "adr-template")
    profile = {**profile, "meta": {**profile["meta"], "name": "!!!"}}
    snippet = navigation_snippet(profile)  # must not raise
    assert snippet is not None
    assert "docs/decisions/" not in snippet


def test_unsluggable_name_optin_adr_records_skip(minimal_profile: dict) -> None:
    """An opted-in adr-template with an unsluggable name drops
    the navigation link, and the drop is visible — a skip record with the
    reason lands on the docs/decisions/ pseudo-path (silent drop → report)."""
    profile = _optin_profile(minimal_profile, "adr-template")
    profile = {**profile, "meta": {**profile["meta"], "name": "!!!"}}
    reasons = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert "docs/decisions/" in reasons
    assert "slug" in reasons["docs/decisions/"]
    snippet = navigation_snippet(profile)  # must not raise
    assert "docs/decisions/" not in snippet
    # Without the opt-in there is still no record (claude-shim semantics).
    silent = {**minimal_profile, "meta": {**minimal_profile["meta"], "name": "!!!"}}
    assert "docs/decisions/" not in {
        rec["path"] for rec in render_skips(silent)
    }


def test_target_skips_adr_with_unsluggable_name(minimal_profile: dict) -> None:
    """Regression (T18 fix round 2): a human skip decision must never
    crash the render. Cyrillic-only meta.name (schema-valid, empty slug) +
    target_skips [adr-template] — render_all and navigation_snippet
    succeed, the reason lands on the directory-pseudo-path record, no ADR
    path reaches navigation."""
    profile = _optin_profile(minimal_profile, "adr-template")
    profile = {
        **profile,
        "meta": {**profile["meta"], "name": "минимальный-клиент"},
        "target_skips": [
            {"target": "adr-template", "reason": "решения ведём в вики"},
        ],
    }
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert all(not path.startswith("docs/decisions/") for path in rendered)
    snippet = navigation_snippet(profile)  # must not raise
    assert "docs/decisions/" not in snippet
    reasons = {rec["path"]: rec["reason"] for rec in render_skips(profile)}
    assert reasons["docs/decisions/"] == "решения ведём в вики"


# ── Navigation links created files only ──────────────────────────────────────


def test_navigation_links_created_knowledge_files(minimal_profile: dict) -> None:
    rendered = _render(minimal_profile, *KNOWLEDGE_TARGETS)
    nav = "\n".join(
        line for line in rendered["AGENTS.md"].splitlines() if line.startswith("- `")
    )
    assert f"`{ARCHITECTURE_MD_PATH}`" in nav
    assert f"`{DOMAIN_MD_PATH}`" in nav
    assert f"`{ADR_PATH}`" in nav
    snippet = navigation_snippet(_optin_profile(minimal_profile, *KNOWLEDGE_TARGETS))
    for path in (ARCHITECTURE_MD_PATH, DOMAIN_MD_PATH, ADR_PATH):
        assert f"`{path}`" in snippet


def test_navigation_omits_knowledge_files_without_optin(minimal_profile: dict) -> None:
    rendered = render_all(minimal_profile, {}, TEMPLATE_VERSION)
    nav = "\n".join(
        line for line in rendered["AGENTS.md"].splitlines() if line.startswith("- `")
    )
    for path in (ARCHITECTURE_MD_PATH, DOMAIN_MD_PATH, ADR_PATH):
        assert f"`{path}`" not in nav
    assert navigation_snippet(minimal_profile) is not None
    snippet = navigation_snippet(minimal_profile)
    for path in (ARCHITECTURE_MD_PATH, DOMAIN_MD_PATH, ADR_PATH):
        assert f"`{path}`" not in snippet


# ── Manifest: retire / slug change ───────────────────────────────────────────


def _client_repo(tmp_path, minimal_profile: dict, *targets: str):
    root = tmp_path / "client"
    root.mkdir()
    profile = _optin_profile(minimal_profile, *targets)
    save_profile(profile, str(root))
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    return root, profile, rendered


def test_update_retires_adr_when_dropped(tmp_path, minimal_profile: dict) -> None:
    root, profile, rendered = _client_repo(tmp_path, minimal_profile, *KNOWLEDGE_TARGETS)
    without_adr = {p: c for p, c in rendered.items() if p != ADR_PATH}
    report = update(str(root), without_adr, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    assert ADR_PATH in {action.path for action in report.retired}
    assert ADR_PATH not in {e["path"] for e in read_manifest(str(root))["files"]}
    # Файл не удаляется — решение за человеком.
    assert (root / ADR_PATH).is_file()


def test_update_retires_old_adr_on_slug_change(tmp_path, minimal_profile: dict) -> None:
    root, _profile, rendered = _client_repo(tmp_path, minimal_profile, "adr-template")
    renamed = {
        **minimal_profile,
        "targets": [*minimal_profile["targets"], "adr-template"],
        "meta": {**minimal_profile["meta"], "name": "renamed-client"},
    }
    fresh = render_all(renamed, {}, TEMPLATE_VERSION)
    new_path = "docs/decisions/ADR-0001-renamed-client.md"
    assert new_path in fresh
    report = update(str(root), fresh, renamed, ADAPTER_VERSION, TEMPLATE_VERSION)
    assert ADR_PATH in {action.path for action in report.retired}
    # Новый путь в манифесте не появляется молча — он proposed (как любой
    # таргет, отсутствовавший в манифесте): решение за человеком.
    assert new_path in {action.path for action in report.proposed}
    manifest = {e["path"]: e["template"] for e in read_manifest(str(root))["files"]}
    assert ADR_PATH not in manifest
