"""Slice E rendering: the «Машинные контракты» section of contracts-map.md.

Contract: ``extra["contracts_inventory"]`` is passed through by the skill
(the generator never runs the analyzer itself). ``None``/absent key -> no
section; ``[]`` -> honest ``contract_not_found`` ("nothing found in the
supported scope", not "no API exists"). Statuses render as-is; untrusted
repo strings (path, detail, diagnostics) are escaped for the markdown
table.

sha256 provenance format: BARE HEX everywhere — the analyzer emits
``hashlib.sha256(...).hexdigest()`` (see ``analyzers/contracts._sha256``)
and the render tests assert that same format (no ``sha256:`` prefix; the
manifest's ``sha256:<hex>`` is a separate, file-hash convention).
"""

from conftest import build_profile_with

from generators.render import TEMPLATE_VERSION, render_all


def _render(extra, **conventions):
    profile = build_profile_with(**{"contracts_map": "generate", **conventions})
    return render_all(profile, {}, TEMPLATE_VERSION, extra=extra)["ai/contracts-map.md"]


def test_inventory_section_renders():
    inv = [{"kind": "openapi", "path": "api/openapi.yaml", "role": "artifact",
            "parse_status": "ok", "refs_status": "ok",
            "sha256": "3b5d2f8e91c4a7609bd6e1a2f3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2",
            "detail": "Billing; paths: 3", "diagnostics": []}]
    content = _render({"contracts_inventory": inv})
    assert "## Машинные контракты" in content
    assert "api/openapi.yaml" in content
    assert "ok" in content
    assert "3b5d2f8e91c4a7609bd6e1a2f3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2" in content


def test_refs_partial_renders_honestly():
    inv = [{"kind": "openapi", "path": "api/x.yaml", "role": "artifact",
            "parse_status": "ok", "refs_status": "partial",
            "sha256": "abc123", "detail": "paths: 1",
            "diagnostics": ["фрагмент внешнего ref не найден"]}]
    content = _render({"contracts_inventory": inv})
    assert "partial" in content and "фрагмент внешнего ref" in content


def test_contract_not_found_wording():
    content = _render({"contracts_inventory": []})
    assert "contract_not_found" in content and "поддержанном" in content


def test_no_inventory_key_no_section():
    assert "Машинные контракты" not in _render(None)


def test_detail_escaped():
    inv = [{"kind": "openapi", "path": "x.yaml", "role": "artifact",
            "parse_status": "ok", "refs_status": "ok", "sha256": "abc123",
            "detail": "T | with pipe\nnewline", "diagnostics": []}]
    content = _render({"contracts_inventory": inv})
    assert "T \\| with pipe" in content


def test_path_escaped_like_detail():
    """Carry-forward (Task 3 review): the table Path cell is repo-sourced
    too and gets the same pipe/newline treatment as Detail."""
    inv = [{"kind": "openapi", "path": "we|rd/openapi.yaml", "role": "artifact",
            "parse_status": "ok", "refs_status": "ok", "sha256": "abc123",
            "detail": "paths: 0", "diagnostics": []}]
    content = _render({"contracts_inventory": inv})
    assert "`we\\|rd/openapi.yaml`" in content


def test_path_truncation_marked():
    """Fix round 1 (LOW): a path clipped by the 80-char bound gets an
    ellipsis marker — a silently truncated path would read as a real
    (wrong) path."""
    long_path = "services/" + "x" * 100 + "/openapi.yaml"
    inv = [{"kind": "openapi", "path": long_path, "role": "artifact",
            "parse_status": "ok", "refs_status": "ok", "sha256": "abc123",
            "detail": "paths: 0", "diagnostics": []}]
    content = _render({"contracts_inventory": inv})
    assert long_path not in content
    assert "`services/" in content and "…" in content


def test_diagnostics_cell_capped():
    """Carry-forward (Task 3 review): more than the cap collapses to the
    first N diagnostics + «…» — the map stays a table, not a log."""
    diags = [f"diag {i}" for i in range(5)]
    inv = [{"kind": "openapi", "path": "x.yaml", "role": "artifact",
            "parse_status": "ok", "refs_status": "not_checked",
            "sha256": "abc123", "detail": "paths: 0", "diagnostics": diags}]
    content = _render({"contracts_inventory": inv})
    assert "diag 0; diag 1; diag 2; …" in content
    assert "diag 4" not in content


def test_pointer_mode_no_inventory_section():
    """Pointer mode is «указатель, не второй индекс»: a full machine-
    contracts inventory table would contradict the pointer prose, so the
    section never renders there — even when the inventory is passed."""
    inv = [{"kind": "openapi", "path": "api/openapi.yaml", "role": "artifact",
            "parse_status": "ok", "refs_status": "ok", "sha256": "abc123",
            "detail": "Billing; paths: 3", "diagnostics": []}]
    content = _render({"contracts_inventory": inv}, contracts_map="pointer")
    assert "Машинные контракты" not in content
    assert "| Kind |" not in content  # no competing index table
    assert "Указатель, не второй индекс" in content  # pointer prose intact


def test_determinism():
    inv = [{"kind": "proto", "path": "a.proto", "role": "artifact",
            "parse_status": "ok", "refs_status": "not_checked",
            "sha256": "abc123", "detail": "services: B", "diagnostics": []}]
    assert _render({"contracts_inventory": inv}) == _render({"contracts_inventory": inv})


def test_json_schema_row_renders_in_table():
    """Slice E2: a json-schema entry renders as a plain table row in the
    same Kind column — no new section for the fourth family."""
    inv = [{"kind": "json-schema", "path": "schemas/user.schema.json",
            "role": "artifact", "parse_status": "ok", "refs_status": "ok",
            "sha256": "deadbeef", "detail": "User; properties: 2",
            "diagnostics": []}]
    content = _render({"contracts_inventory": inv})
    assert "| json-schema |" in content
    assert "schemas/user.schema.json" in content
    assert "User; properties: 2" in content


def test_json_schema_data_not_endpoints_prose():
    """Slice E2 honesty note: json-schema entries are DATA schemas, not
    endpoints — the section intro says so explicitly."""
    content = _render({"contracts_inventory": []})
    assert "схемы ДАННЫХ, не endpoint" in content


def test_json_schema_render_deterministic():
    inv = [{"kind": "json-schema", "path": "s.schema.json", "role": "artifact",
            "parse_status": "ok", "refs_status": "not_checked",
            "sha256": "abc123", "detail": "properties: 1", "diagnostics": []}]
    assert _render({"contracts_inventory": inv}) == _render({"contracts_inventory": inv})


def test_truncation_marker_renders_as_note_not_row():
    """Fix wave (Important): a synthetic kind-«inventory» entry (walk
    truncation marker from discover) renders as a diagnostics note, never
    as a table row — and its presence suppresses the false
    contract_not_found on a repo that HAS (truncated-away) specs."""
    note = "обход ограничен 1 файлами — инвентаризация может быть неполной"
    inv = [{"kind": "inventory", "path": "", "parse_status": "ok",
            "refs_status": "not_checked", "sha256": "",
            "detail": note, "diagnostics": [note]}]
    content = _render({"contracts_inventory": inv})
    assert note in content
    assert "contract_not_found" not in content
    # a table row would start "| inventory |" — the marker is not an artifact
    assert "| inventory |" not in content


def test_postman_row_renders_in_table():
    """Slice E3: a postman entry renders as a plain table row in the same
    Kind column — no new section for the fifth family."""
    inv = [{"kind": "postman", "path": "postman/billing.postman_collection.json",
            "role": "artifact", "parse_status": "ok",
            "refs_status": "not_checked", "sha256": "feedface",
            "detail": "Billing examples; requests: 3", "diagnostics": []}]
    content = _render({"contracts_inventory": inv})
    assert "| postman |" in content
    assert "postman/billing.postman_collection.json" in content
    assert "Billing examples; requests: 3" in content
    assert "not_checked" in content


def test_postman_examples_not_contract_prose():
    """Slice E3 honesty note: postman entries are EXAMPLE collections, not
    a normative contract — the section intro says so explicitly."""
    content = _render({"contracts_inventory": []})
    assert "коллекции ПРИМЕРОВ, не нормативный контракт" in content


def test_postman_render_deterministic():
    inv = [{"kind": "postman", "path": "c.postman_collection.json",
            "role": "artifact", "parse_status": "ok",
            "refs_status": "not_checked", "sha256": "abc123",
            "detail": "C; requests: 1", "diagnostics": []}]
    assert _render({"contracts_inventory": inv}) == _render({"contracts_inventory": inv})
