"""Slice E integration: the machine-contracts inventory against the core
gates matrix.

Each test drives the REAL pipeline on a tmp repo or the fixture profile —
``analyzers.contracts.discover`` output flows through ``render_all`` /
``render_skips`` / ``write_manifest`` / ``update`` exactly as the skill
orchestrates it, no stubs. The gates must act on the inventory-carrying
contracts-map like on any other generated file: contracts_map mode,
``target_skips``, ``readiness: mvp``, augment preservation, the update
conflict question — plus the human scan-exclusion READ boundary inside
``discover`` itself (skip zones forbid reading, not just writing).
"""

import textwrap
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft7Validator

from conftest import build_profile_with

from analyzers.contracts import ANALYZER_VERSION, discover
from generators.manifest import update, write_manifest
from generators.paths import MANIFEST_NAME, NAV_SNIPPET_NAME
from generators.render import (
    AGENTS_MD_PATH,
    CONTRACTS_MAP_PATH,
    TEMPLATE_VERSION,
    render_all,
    render_skips,
)

BILLING_SPEC = """\
    openapi: 3.0.0
    info: {title: Billing}
    paths:
      /pay: {post: {responses: {200: {description: ok}}}}
    """

SHIPPING_SPEC = """\
    openapi: 3.0.0
    info: {title: Shipping}
    paths:
      /track: {get: {responses: {200: {description: ok}}}}
    """


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def _render(profile: dict, extra: dict) -> str:
    return render_all(profile, {}, TEMPLATE_VERSION, extra=extra)[CONTRACTS_MAP_PATH]


# ── Gate 1: contracts_map=generate + the contracts-map target ────────────────


def test_generate_target_gets_inventory(tmp_path):
    """The happy path end-to-end: a real repo with an OpenAPI spec goes
    through discover -> render_all, and the map carries the inventory
    section with the analyzer's own provenance values."""
    _write(tmp_path, "services/billing/openapi.yaml", BILLING_SPEC)
    inventory = discover(tmp_path)
    assert [c["path"] for c in inventory] == ["services/billing/openapi.yaml"]
    entry = inventory[0]
    assert entry["parse_status"] == "ok" and entry["refs_status"] == "ok"

    content = _render(build_profile_with(contracts_map="generate"),
                      {"contracts_inventory": inventory})
    assert "## Машинные контракты" in content
    assert "services/billing/openapi.yaml" in content
    # Provenance: the analyzer's bare-hex sha256 lands in the table verbatim.
    assert entry["sha256"] in content
    assert f"analyzer v{ANALYZER_VERSION}" in content


# ── Gate 2: contracts_map=pointer — no competing index content ───────────────


def test_pointer_mode_no_competing_map(tmp_path):
    """Pointer mode is «указатель, не второй индекс»: the file renders as
    the bare pointer list, and even a non-empty passed inventory never
    produces the machine-contracts table there."""
    _write(tmp_path, "services/billing/openapi.yaml", BILLING_SPEC)
    inventory = discover(tmp_path)
    profile = build_profile_with(contracts_map="pointer")
    content = _render(profile, {"contracts_inventory": inventory})
    assert "Машинные контракты" not in content
    assert "| Kind |" not in content  # no inventory table
    assert "contract_not_found" not in content
    assert "Указатель, не второй индекс" in content  # pointer prose intact


# ── Gate 3: target_skips: [contracts-map] ────────────────────────────────────


def test_target_skips_respected():
    """A human target skip removes the map from the render entirely (even
    with an inventory passed) and leaves the skip record with the human's
    reason for the run report."""
    profile = build_profile_with(contracts_map="generate")
    profile["target_skips"] = [
        {"target": "contracts-map", "reason": "человек оставил рукописную карту"}
    ]
    rendered = render_all(profile, {}, TEMPLATE_VERSION,
                          extra={"contracts_inventory": []})
    assert CONTRACTS_MAP_PATH not in rendered
    skips = {r["path"]: r["reason"] for r in render_skips(profile)}
    assert CONTRACTS_MAP_PATH in skips
    assert "рукописную карту" in skips[CONTRACTS_MAP_PATH]


# ── Gate 4: readiness: mvp — contracts-map is outside MVP_PATHS ──────────────


def test_readiness_mvp_no_contracts_map():
    """Strict MVP renders only AGENTS.md + ai/module-index.md; the map (with
    or without an inventory) is not rendered and is recorded as a skip."""
    profile = build_profile_with(contracts_map="generate")
    profile["readiness"] = "mvp"
    rendered = render_all(profile, {}, TEMPLATE_VERSION,
                          extra={"contracts_inventory": [
                              {"kind": "openapi", "path": "x.yaml",
                               "role": "artifact", "parse_status": "ok",
                               "refs_status": "ok", "sha256": "abc123",
                               "detail": "paths: 1", "diagnostics": []}]})
    assert CONTRACTS_MAP_PATH not in rendered
    assert AGENTS_MD_PATH in rendered and "ai/module-index.md" in rendered
    skips = {r["path"]: r["reason"] for r in render_skips(profile)}
    assert CONTRACTS_MAP_PATH in skips
    assert "mvp" in skips[CONTRACTS_MAP_PATH]


# ── Gate 5: augment — hand-written AGENTS.md untouched, .scaffold/* written ──


def test_augment_writes_only_scaffold_dir(tmp_path):
    """Augment init with a hand-written AGENTS.md: the file is preserved
    byte-for-byte, the scaffold layer (incl. the inventory-carrying map) is
    written, and the manifest lands last in .scaffold/. The tmp repo has no
    specs, so the map shows the honest contract_not_found — an empty
    inventory is passed as [], not omitted."""
    handwritten = "# Наш AGENTS.md\n\nПравила команды, не сгенерированные.\n"
    (tmp_path / AGENTS_MD_PATH).write_text(handwritten, encoding="utf-8")

    profile = build_profile_with(contracts_map="generate")
    profile["meta"] = {**profile["meta"], "mode": "augment"}
    inventory = discover(tmp_path)  # no contract artifacts in this repo
    assert inventory == []
    rendered = render_all(profile, {}, TEMPLATE_VERSION,
                          extra={"contracts_inventory": inventory})
    assert "contract_not_found" in rendered[CONTRACTS_MAP_PATH]

    skips = write_manifest(str(tmp_path), rendered, profile,
                           "0.1.0", TEMPLATE_VERSION)
    assert (tmp_path / AGENTS_MD_PATH).read_text(encoding="utf-8") == handwritten
    assert (tmp_path / CONTRACTS_MAP_PATH).is_file()
    assert (tmp_path / MANIFEST_NAME).is_file()
    preserved = {a.path: a.reason for a in skips}
    assert AGENTS_MD_PATH in preserved
    assert "preserved" in preserved[AGENTS_MD_PATH]
    assert NAV_SNIPPET_NAME in preserved  # the insert-into-AGENTS.md snippet


# ── Gate 6: manual edit of the managed map -> conflict question intact ───────


def test_manual_edit_conflict_intact(tmp_path):
    """A human edit of the managed contracts-map is not bypassed by the
    inventory: update reports the conflict question and leaves the file
    alone. When the file is NOT hand-edited, a changed inventory flows
    through the normal update path (regenerated, no conflict)."""
    _write(tmp_path, "services/billing/openapi.yaml", BILLING_SPEC)
    profile = build_profile_with(contracts_map="generate")
    rendered = render_all(profile, {}, TEMPLATE_VERSION,
                          extra={"contracts_inventory": discover(tmp_path)})
    write_manifest(str(tmp_path), rendered, profile, "0.1.0", TEMPLATE_VERSION)

    # The repo grows a second spec and the map file gets a manual edit.
    _write(tmp_path, "services/shipping/openapi.yaml", SHIPPING_SPEC)
    map_file = tmp_path / CONTRACTS_MAP_PATH
    map_file.write_text(
        map_file.read_text(encoding="utf-8") + "\n<!-- ручная правка -->\n",
        encoding="utf-8",
    )
    fresh = render_all(profile, {}, TEMPLATE_VERSION,
                       extra={"contracts_inventory": discover(tmp_path)})
    report = update(str(tmp_path), fresh, profile, "0.1.0", TEMPLATE_VERSION)
    conflict = next(a for a in report.conflicts if a.path == CONTRACTS_MAP_PATH)
    assert "manual edit" in conflict.reason
    assert set(conflict.options) == {"keep-local", "regenerate"}
    assert "ручная правка" in map_file.read_text(encoding="utf-8")  # untouched

    # Control: without the manual edit the same inventory delta updates
    # cleanly — the conflict was the human edit, not the inventory.
    map_file.write_text(rendered[CONTRACTS_MAP_PATH], encoding="utf-8")
    report = update(str(tmp_path), fresh, profile, "0.1.0", TEMPLATE_VERSION)
    updated = [a.path for a in report.updated]
    assert CONTRACTS_MAP_PATH in updated
    assert "services/shipping/openapi.yaml" in map_file.read_text(encoding="utf-8")
    assert not report.has_conflicts


# ── Gate 7: profile.skip zones block READING in discover ─────────────────────


def test_skip_list_blocks_reading(tmp_path):
    """Human scan exclusions forbid reading, not just writing: specs inside
    skip zones never reach the inventory (walk, extra_sources, and ref
    targets alike), so nothing from those zones can leak into the map."""
    _write(tmp_path, "services/legacy/openapi.yaml", BILLING_SPEC)
    _write(tmp_path, "services/billing/openapi.yaml", SHIPPING_SPEC)
    _write(tmp_path, "zones/custom-api.json", '{"openapi": "3.0.0", "paths": {}}')

    inventory = discover(
        tmp_path,
        extra_sources=[{"path": "zones/custom-api.json", "kind": "openapi"}],
        skip=frozenset({"services/legacy", "zones"}),
    )
    paths = sorted(c["path"] for c in inventory)
    assert paths == ["services/billing/openapi.yaml"]

    content = _render(build_profile_with(contracts_map="generate"),
                      {"contracts_inventory": inventory})
    assert "legacy" not in content
    assert "zones/" not in content


# ── Schema: conventions.contracts_sources (fix wave, minor) ──────────────────


@pytest.fixture()
def schema_validator():
    schema = yaml.safe_load(
        (Path(__file__).resolve().parents[1] / "skills" / "scaffold"
         / "scaffold.profile.schema.yaml").read_text(encoding="utf-8"))
    return Draft7Validator(schema)


def test_contracts_sources_valid_entry_passes_schema(schema_validator):
    profile = build_profile_with(
        contracts_map="generate",
        contracts_sources=[{"path": "schema/api.json", "kind": "openapi"}])
    assert not list(schema_validator.iter_errors(profile))


def test_contracts_sources_missing_path_or_kind_fails(schema_validator):
    for broken in ({"kind": "openapi"}, {"path": "schema/api.json"}):
        profile = build_profile_with(contracts_map="generate",
                                     contracts_sources=[broken])
        errors = list(schema_validator.iter_errors(profile))
        assert errors, f"schema must reject {broken}"


def test_contracts_sources_unknown_extra_rejected(schema_validator):
    profile = build_profile_with(
        contracts_map="generate",
        contracts_sources=[{"path": "schema/api.json", "kind": "openapi",
                            "family": "openapi"}])
    errors = list(schema_validator.iter_errors(profile))
    assert errors and any("family" in e.message for e in errors)
