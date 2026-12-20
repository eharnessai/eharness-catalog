"""Tests for the machine-contract inventory (slice E, Tasks 1-2).

OpenAPI/Swagger discovery with honest separate statuses: parse_status
(ok|unparseable) and refs_status (ok|missing|partial|not_checked), plus
the read boundary (size cap, symlinks, skip set, per-file diagnostics).
Task 2 adds protobuf (token-aware, candidate-root import resolution) and
GraphQL (lexical classification: comments never define document class).
Slice E2 adds JSON Schema: ``*.schema.json`` basename convention plus
explicit ``contracts_sources`` entries with ``kind: json-schema``;
``parse_status`` ok = valid JSON object, refs reuse the OpenAPI resolver.
"""

import hashlib
from pathlib import Path

import textwrap

from analyzers.contracts import ANALYZER_VERSION, discover


def _write(tmp_path: Path, rel: str, text: str) -> Path:
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text), encoding="utf-8")
    return p


def test_openapi_ok(tmp_path):
    _write(tmp_path, "services/billing/openapi.yaml", """\
        openapi: 3.0.0
        info: {title: Billing}
        paths:
          /pay: {post: {responses: {200: {description: ok}}}}
        """)
    (c,) = discover(tmp_path)
    assert c["kind"] == "openapi"
    assert c["path"] == "services/billing/openapi.yaml"
    assert c["parse_status"] == "ok"
    assert c["refs_status"] == "ok"  # no refs — nothing to check
    assert c["sha256"] == hashlib.sha256(
        (tmp_path / "services/billing/openapi.yaml").read_bytes()).hexdigest()
    assert c["diagnostics"] == []


def test_local_ref_missing_is_missing_not_ok(tmp_path):
    _write(tmp_path, "openapi.yaml", """\
        openapi: 3.0.0
        paths: {}
        components:
          schemas:
            Money: {$ref: "#/components/schemas/Missing"}
        """)
    assert discover(tmp_path)[0]["refs_status"] == "missing"


def test_external_ref_file_exists_but_fragment_missing_is_partial(tmp_path):
    _write(tmp_path, "api/openapi.yaml", """\
        openapi: 3.0.0
        paths: {}
        components: {schemas: {M: {$ref: "./common.yaml#/Schemas/Money"}}}
        """)
    _write(tmp_path, "api/common.yaml", "Schemas: {Other: {type: object}}\n")
    c = discover(tmp_path)[0]
    assert c["refs_status"] == "partial"
    assert any("Schemas/Money" in d for d in c["diagnostics"])


def test_external_ref_file_missing_is_missing(tmp_path):
    _write(tmp_path, "api/openapi.yaml", """\
        openapi: 3.0.0
        paths: {}
        components: {schemas: {M: {$ref: "./common.yaml#/Schemas/Money"}}}
        """)
    assert discover(tmp_path)[0]["refs_status"] == "missing"


def test_remote_ref_is_not_checked(tmp_path):
    _write(tmp_path, "openapi.yaml", """\
        openapi: 3.0.0
        paths: {}
        components: {schemas: {M: {$ref: "https://example.com/x.yaml"}}}
        """)
    c = discover(tmp_path)[0]
    assert c["refs_status"] == "not_checked"
    assert any("remote" in d.lower() for d in c["diagnostics"])


def test_unparseable_is_diagnostic_not_crash(tmp_path):
    _write(tmp_path, "openapi.yaml", "{{{ not yaml\n  broken")
    c = discover(tmp_path)[0]
    assert c["parse_status"] == "unparseable" and c["refs_status"] == "not_checked"


def test_pruned_and_symlinks(tmp_path):
    _write(tmp_path, "node_modules/p/openapi.yaml", "openapi: 3.0.0\npaths: {}\n")
    _write(tmp_path, "real/openapi.yaml", "openapi: 3.0.0\npaths: {}\n")
    (tmp_path / "linked").symlink_to(tmp_path / "node_modules", target_is_directory=True)
    got = discover(tmp_path)
    assert [c["path"] for c in got] == ["real/openapi.yaml"]


def test_big_spec_is_diagnostic(tmp_path):
    _write(tmp_path, "openapi.yaml",
           "openapi: 3.0.0\npaths: {}\ndesc: " + "x" * (1024 * 1024 + 1))
    c = discover(tmp_path)[0]
    assert any("1 MiB" in d or "размер" in d.lower() for d in c["diagnostics"])


def test_extra_source_nonstandard_name(tmp_path):
    _write(tmp_path, "schema/api.json", '{"openapi": "3.0.0", "paths": {}}')
    got = discover(tmp_path,
                   extra_sources=[{"path": "schema/api.json", "kind": "openapi"}])
    assert got and got[0]["kind"] == "openapi"


def test_extra_source_proto_family_parsed_as_proto(tmp_path):
    """Fix round 1: kind dispatch — a nonstandard-named proto source is
    parsed by the proto family (services in detail), not mis-parsed as
    OpenAPI -> unparseable."""
    _write(tmp_path, "schema/billing.txt",
           'syntax = "proto3";\n'
           "service Billing { rpc Pay (PayRequest) returns (PayResponse); }\n"
           "message PayRequest { string id = 1; }\n")
    (c,) = discover(tmp_path,
                    extra_sources=[{"path": "schema/billing.txt", "kind": "proto"}])
    assert c["kind"] == "proto" and c["parse_status"] == "ok"
    assert "Billing" in c["detail"]


def test_extra_source_graphql_family_indexed(tmp_path):
    _write(tmp_path, "schema/api.txt", "type Query { ok: Boolean }\n")
    (c,) = discover(tmp_path,
                    extra_sources=[{"path": "schema/api.txt", "kind": "graphql"}])
    assert c["kind"] == "graphql" and c["parse_status"] == "ok"


def test_extra_source_graphql_without_schema_is_honest_entry(tmp_path):
    """Executable-only document declared as graphql: not silently dropped —
    an entry with the reason in diagnostics (declared sources are provenance)."""
    _write(tmp_path, "schema/ops.txt", "query GetBill { billing { id } }\n")
    (c,) = discover(tmp_path,
                    extra_sources=[{"path": "schema/ops.txt", "kind": "graphql"}])
    assert c["parse_status"] == "unparseable" and c["refs_status"] == "not_checked"
    assert any("type-system" in d for d in c["diagnostics"])


def test_extra_source_unknown_kind_is_honest_diagnostic(tmp_path):
    _write(tmp_path, "schema/api.txt", "openapi: 3.0.0\npaths: {}\n")
    (c,) = discover(tmp_path,
                    extra_sources=[{"path": "schema/api.txt", "kind": "asyncapi"}])
    assert c["kind"] == "asyncapi"
    assert c["parse_status"] == "unparseable" and c["refs_status"] == "not_checked"
    assert any("asyncapi" in d and "not parsed" in d for d in c["diagnostics"])


def test_mixed_cycle_is_diagnostic_not_error(tmp_path):
    _write(tmp_path, "openapi.yaml", """\
        openapi: 3.0.0
        paths: {}
        components: {schemas: {A: {$ref: "./b.yaml#/B"}}}
        """)
    _write(tmp_path, "b.yaml",
           'B: {$ref: "./openapi.yaml#/components/schemas/A"}\n')
    c = discover(tmp_path)[0]
    assert c["refs_status"] in ("ok", "partial", "missing")  # no crash; honest status


def test_external_doc_local_ref_resolved_against_itself(tmp_path):
    # A `#/` ref inside an external document resolves against THAT document,
    # never against the root spec (fix round 1, HIGH-1). The name is placed
    # at the ROOT spec's top level: wrong-document resolution would succeed
    # there, correct resolution (b.yaml) must report missing.
    _write(tmp_path, "openapi.yaml", """\
        openapi: 3.0.0
        paths: {}
        components: {schemas: {M: {$ref: "./b.yaml#/B"}}}
        NoSuchThing: {type: object}
        """)
    _write(tmp_path, "b.yaml", 'B: {$ref: "#/NoSuchThing"}\n')
    c = discover(tmp_path)[0]
    assert c["refs_status"] == "missing"
    assert any("local ref not found: #/NoSuchThing" in d for d in c["diagnostics"])
    assert not any("external fragment not found" in d for d in c["diagnostics"])


def test_external_ref_existing_fragment_is_ok(tmp_path):
    # The pointer form after "#" starts with "/", the walker must not strip
    # two chars (fix round 1, HIGH-2): existing fragment -> ok.
    _write(tmp_path, "api/openapi.yaml", """\
        openapi: 3.0.0
        paths: {}
        components: {schemas: {M: {$ref: "./common.yaml#/Schemas/Money"}}}
        """)
    _write(tmp_path, "api/common.yaml", "Schemas: {Money: {type: object}}\n")
    c = discover(tmp_path)[0]
    assert c["refs_status"] == "ok"
    assert c["diagnostics"] == []


def test_skip_blocks_reading_external_ref(tmp_path):
    # skip forbids READING: a $ref into a skip-listed subtree is never
    # loaded/parsed (fix round 1, MED-3).
    _write(tmp_path, "openapi.yaml", """\
        openapi: 3.0.0
        paths: {}
        components: {schemas: {M: {$ref: "./secret/common.yaml#/Schemas/Money"}}}
        """)
    _write(tmp_path, "secret/common.yaml", "Schemas: {Money: {type: object}}\n")
    c = discover(tmp_path, skip=frozenset({"secret"}))[0]
    assert c["refs_status"] == "not_checked"
    assert any("skip" in d.lower() for d in c["diagnostics"])


def test_same_dir_root_and_external_dont_share_ref_dedup(tmp_path):
    # Dedup cache is keyed by document identity, not directory: the root's
    # valid `#/Local` (checked first) must not mask an external doc's
    # dangling `#/Local` in the same directory (fix round 2, HIGH-1).
    _write(tmp_path, "api/openapi.yaml", """\
        openapi: 3.0.0
        paths: {}
        Local: {type: object}
        components:
          schemas:
            RootRef: {$ref: "#/Local"}
            S: {$ref: "./common.yaml#/S"}
        """)
    _write(tmp_path, "api/common.yaml", 'S: {$ref: "#/Local"}\n')
    c = discover(tmp_path)[0]
    assert c["refs_status"] == "missing"
    assert any("local ref not found: #/Local" in d for d in c["diagnostics"])


def test_ref_through_file_symlink_is_not_checked(tmp_path):
    # The symlink check must fire on the pre-resolve ref path: resolve()
    # canonicalizes symlinks and would hide them from the read boundary
    # (fix round 2, MED-2).
    _write(tmp_path, "api/openapi.yaml", """\
        openapi: 3.0.0
        paths: {}
        components: {schemas: {M: {$ref: "./link.yaml#/B"}}}
        """)
    _write(tmp_path, "api/target.yaml", "B: {type: object}\n")
    (tmp_path / "api/link.yaml").symlink_to(tmp_path / "api/target.yaml")
    c = discover(tmp_path)[0]
    assert c["refs_status"] == "not_checked"
    assert any("symlink" in d.lower() for d in c["diagnostics"])


def test_openapi31_gets_note(tmp_path):
    _write(tmp_path, "openapi.yaml", "openapi: 3.1.0\npaths: {}\n")
    c = discover(tmp_path)[0]
    assert c["parse_status"] == "ok"
    assert any("3.1" in d for d in c["diagnostics"])


def test_skip_excludes_paths_and_dirs_from_discovery(tmp_path):
    _write(tmp_path, "secret/openapi.yaml", "openapi: 3.0.0\npaths: {}\n")
    _write(tmp_path, "docs/openapi.yaml", "openapi: 3.0.0\npaths: {}\n")
    _write(tmp_path, "openapi.yaml", "openapi: 3.0.0\npaths: {}\n")
    got = discover(tmp_path, skip=frozenset({"secret", "docs/openapi.yaml"}))
    assert [c["path"] for c in got] == ["openapi.yaml"]


def test_skip_forbids_reading_extra_source(tmp_path):
    _write(tmp_path, "hidden/api.yaml", "openapi: 3.0.0\npaths: {}\n")
    got = discover(
        tmp_path,
        extra_sources=[{"path": "hidden/api.yaml", "kind": "openapi"}],
        skip=frozenset({"hidden"}),
    )
    assert got == []


def test_proto_public_import_and_roots(tmp_path):
    _write(tmp_path, "protos/api/billing.proto", """\
        syntax = "proto3";
        import public "common/types.proto";
        service Billing { rpc Pay (PayRequest) returns (PayResponse); }
        message PayRequest { string id = 1; }
        """)
    _write(tmp_path, "protos/common/types.proto", 'syntax = "proto3";\n')
    # Filter by path: types.proto is itself a .proto artifact in scope, so
    # filtering by kind alone would match both files.
    (c,) = [c for c in discover(tmp_path) if c["path"] == "protos/api/billing.proto"]
    assert c["refs_status"] == "ok"  # candidate root protos/ covers the import
    assert "Billing" in c["detail"]


def test_proto_import_unresolvable_is_not_checked(tmp_path):
    _write(tmp_path, "api/x.proto", 'import "outside/dep.proto";\nservice X {}\n')
    c = discover(tmp_path)[0]
    assert c["refs_status"] == "not_checked"  # no candidate root has outside/ — honest


def test_proto_import_resolving_outside_root_is_not_checked(tmp_path):
    # Candidate roots stop at the repo root: a target that only exists in a
    # sibling tree ABOVE the root must not produce a false ok (fix round 1, MED-5).
    repo = tmp_path / "repo"
    (repo / "api").mkdir(parents=True)
    (tmp_path / "dep").mkdir()
    (tmp_path / "dep" / "dep.proto").write_text('syntax = "proto3";\n')
    (repo / "api" / "x.proto").write_text('import "dep/dep.proto";\nservice X {}\n')
    c = discover(repo)[0]
    assert c["refs_status"] == "not_checked"


def test_proto_formatting_agnostic(tmp_path):
    _write(tmp_path, "x.proto", 'syntax="proto3";\n  service   X   {\n}\n')
    (c,) = discover(tmp_path)
    assert "X" in c["detail"]


def test_proto_oversize_is_diagnostic_not_crash(tmp_path):
    _write(tmp_path, "big.proto", "message M {}\n" + "x" * (1024 * 1024 + 1))
    (c,) = discover(tmp_path)
    assert c["parse_status"] == "unparseable"
    assert any("1 MiB" in d for d in c["diagnostics"])


def test_graphql_extend_type_is_schema(tmp_path):
    _write(tmp_path, "g/ext.graphql", "extend type Invoice { createdAt: DateTime }\n")
    (c,) = discover(tmp_path)
    assert c["kind"] == "graphql" and c["refs_status"] == "not_checked"


def test_graphql_comment_trick_ignored(tmp_path):
    _write(tmp_path, "g/queries.graphql",
           "# type Query\nquery GetBill { billing { id } }\n")
    assert [c for c in discover(tmp_path) if c["kind"] == "graphql"] == []


def test_graphql_schema_keyword_variant(tmp_path):
    _write(tmp_path, "g/schema.graphql", "schema\n{\n  query: Root\n}\n")
    (c,) = discover(tmp_path)
    assert c["kind"] == "graphql"
    # `query: Root` inside a schema block is an operation-type mapping
    # (type-system), not an executable operation (fix round 1, MINOR-8).
    assert not any("mixed" in d.lower() for d in c["diagnostics"])


def test_graphql_mixed_document_is_diagnostic(tmp_path):
    _write(tmp_path, "g/mixed.graphql",
           "type Query { ok: Boolean }\nfragment F on Bill { id }\n")
    (c,) = discover(tmp_path)
    assert any("mixed" in d.lower() or "смешанн" in d.lower()
               for d in c["diagnostics"])


def test_analyzer_version_present():
    assert isinstance(ANALYZER_VERSION, str) and ANALYZER_VERSION


def test_walk_truncation_emits_marker_not_silent(tmp_path, monkeypatch):
    """Fix wave (Important): hitting MAX_WALK_FILES must be visible. A
    silent stop could cut the walk BEFORE a spec in walk order, discover
    would return [] and the map would render a false contract_not_found
    on a repo that HAS specs. The synthetic kind-«inventory» entry is the
    marker channel."""
    _write(tmp_path, "aaa.txt", "filler\n")
    _write(tmp_path, "openapi.yaml", "openapi: 3.0.0\npaths: {}\n")
    # Control: unpatched, the repo's spec IS found (truncation order matters).
    assert [c["kind"] for c in discover(tmp_path)] == ["openapi"]

    monkeypatch.setattr("analyzers.contracts.MAX_WALK_FILES", 1)
    got = discover(tmp_path)
    assert not any(c["kind"] == "openapi" for c in got)  # spec truncated away
    (marker,) = [c for c in got if c["kind"] == "inventory"]
    assert marker["path"] == ""
    assert marker["parse_status"] == "ok"
    assert marker["refs_status"] == "not_checked"
    assert marker["sha256"] == ""
    assert "неполной" in marker["detail"]
    assert marker["diagnostics"]  # the reason also travels in diagnostics


# ── Slice E2: JSON Schema (*.schema.json + contracts_sources) ────────────────


def test_json_schema_discovered_ok(tmp_path):
    _write(tmp_path, "schemas/user.schema.json", """\
        {
          "title": "User",
          "type": "object",
          "properties": {"id": {"type": "integer"},
                         "name": {"type": "string"}}
        }
        """)
    (c,) = discover(tmp_path)
    assert c["kind"] == "json-schema"
    assert c["path"] == "schemas/user.schema.json"
    assert c["parse_status"] == "ok"
    assert c["refs_status"] == "ok"  # no refs — nothing to check
    assert "User" in c["detail"] and "properties: 2" in c["detail"]
    assert c["sha256"] == hashlib.sha256(
        (tmp_path / "schemas/user.schema.json").read_bytes()).hexdigest()
    assert c["diagnostics"] == []


def test_json_schema_detail_without_title_is_properties_only(tmp_path):
    _write(tmp_path, "plain.schema.json",
           '{"type": "object", "properties": {"a": {"type": "string"}}}')
    (c,) = discover(tmp_path)
    assert c["detail"] == "properties: 1"


def test_json_schema_no_properties_is_zero(tmp_path):
    _write(tmp_path, "t.schema.json", '{"title": "T", "type": "string"}')
    (c,) = discover(tmp_path)
    assert "properties: 0" in c["detail"]


def test_json_schema_local_ref_missing(tmp_path):
    _write(tmp_path, "s.schema.json", """\
        {"type": "object",
         "properties": {"a": {"$ref": "#/definitions/A"}}}
        """)
    c = discover(tmp_path)[0]
    assert c["refs_status"] == "missing"
    assert any("local ref not found" in d for d in c["diagnostics"])


def test_json_schema_external_relative_ref_partial(tmp_path):
    # Target file exists, the fragment inside it does not -> partial,
    # same resolver semantics as OpenAPI.
    _write(tmp_path, "api/root.schema.json",
           '{"properties": {"m": {"$ref": "common.schema.json#/Props/Money"}}}')
    _write(tmp_path, "api/common.schema.json",
           '{"Props": {"Other": {"type": "object"}}}')
    (c,) = [c for c in discover(tmp_path) if c["path"] == "api/root.schema.json"]
    assert c["refs_status"] == "partial"
    assert any("external fragment not found" in d for d in c["diagnostics"])


def test_json_schema_remote_ref_not_checked(tmp_path):
    _write(tmp_path, "s.schema.json",
           '{"properties": {"m": {"$ref": "https://example.com/x.json"}}}')
    c = discover(tmp_path)[0]
    assert c["refs_status"] == "not_checked"
    assert any("remote" in d.lower() for d in c["diagnostics"])


def test_json_schema_unparseable(tmp_path):
    _write(tmp_path, "broken.schema.json", "{not json at all")
    c = discover(tmp_path)[0]
    assert c["parse_status"] == "unparseable"
    assert c["refs_status"] == "not_checked"


def test_json_schema_non_object_root_unparseable(tmp_path):
    # ok = valid JSON *object*; a bare array/scalar is not a schema document.
    _write(tmp_path, "list.schema.json", "[1, 2, 3]")
    (c,) = discover(tmp_path)
    assert c["parse_status"] == "unparseable"
    assert c["refs_status"] == "not_checked"


def test_json_schema_cycle_is_diagnostic_not_error(tmp_path):
    _write(tmp_path, "a.schema.json",
           '{"properties": {"b": {"$ref": "b.schema.json#/B"}}}')
    _write(tmp_path, "b.schema.json",
           '{"B": {"$ref": "a.schema.json#/properties/b"}}')
    got = discover(tmp_path)
    assert all(c["parse_status"] == "ok" for c in got)
    assert any(c["refs_status"] != "unparseable" for c in got)  # no crash


def test_arbitrary_json_not_indexed(tmp_path):
    # Only the *.schema.json basename convention (case-sensitive suffix)
    # is auto-discovered; arbitrary .json files are not contract artifacts.
    _write(tmp_path, "data/config.json", '{"anything": true}')
    _write(tmp_path, "data/tsconfig.json", '{"compilerOptions": {}}')
    _write(tmp_path, "data/user.SCHEMA.JSON", '{"title": "wrong case"}')
    assert discover(tmp_path) == []


def test_extra_source_json_schema_nonstandard_name(tmp_path):
    _write(tmp_path, "schema/models.json",
           '{"title": "Models", "properties": {"a": {"type": "string"}}}')
    (c,) = discover(tmp_path, extra_sources=[
        {"path": "schema/models.json", "kind": "json-schema"}])
    assert c["kind"] == "json-schema"
    assert c["parse_status"] == "ok"
    assert "properties: 1" in c["detail"]


def test_skip_blocks_json_schema_reading(tmp_path):
    _write(tmp_path, "secret/s.schema.json", '{"title": "S"}')
    assert discover(tmp_path, skip=frozenset({"secret"})) == []


# ── Slice E3: Postman Collections (*.postman_collection.json + contracts_sources) ──


def test_postman_collection_discovered_ok(tmp_path):
    _write(tmp_path, "postman/billing.postman_collection.json", """\
        {
          "info": {
            "name": "Billing examples",
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"
          },
          "item": [
            {"name": "Pay", "request": {"method": "POST", "url": "https://api/pay"}}
          ]
        }
        """)
    (c,) = discover(tmp_path)
    assert c["kind"] == "postman"
    assert c["path"] == "postman/billing.postman_collection.json"
    assert c["parse_status"] == "ok"
    assert c["refs_status"] == "not_checked"  # Postman vars/links live outside the repo
    assert "Billing examples" in c["detail"] and "requests: 1" in c["detail"]
    assert c["sha256"] == hashlib.sha256(
        (tmp_path / "postman/billing.postman_collection.json").read_bytes()).hexdigest()
    assert c["diagnostics"] == []


def test_postman_item_array_signature_without_schema(tmp_path):
    # No info.schema, but a top-level `item` array is collection evidence too.
    _write(tmp_path, "c.postman_collection.json",
           '{"info": {"name": "C"}, "item": '
           '[{"name": "r", "request": {"url": "x"}}]}')
    (c,) = discover(tmp_path)
    assert c["kind"] == "postman"
    assert c["parse_status"] == "ok"
    assert "requests: 1" in c["detail"]


def test_postman_nested_item_tree_request_count(tmp_path):
    # Folders nest via `item`; only entries carrying `request` are leaves.
    _write(tmp_path, "deep.postman_collection.json", """\
        {
          "info": {"name": "Deep",
                   "schema": "https://schema.getpostman.com/json/collection/v2.0.0/collection.json"},
          "item": [
            {"name": "f1", "item": [
              {"name": "a", "request": {"method": "GET"}},
              {"name": "f2", "item": [
                {"name": "b", "request": {"method": "GET"}},
                {"name": "not-a-request"}
              ]}
            ]},
            {"name": "c", "request": {"method": "POST"}},
            {"name": "f3", "item": []}
          ]
        }
        """)
    (c,) = discover(tmp_path)
    assert c["parse_status"] == "ok"
    assert "requests: 3" in c["detail"]


def test_postman_detail_without_name_is_requests_only(tmp_path):
    _write(tmp_path, "anon.postman_collection.json",
           '{"info": {}, "item": [{"request": {"url": "x"}}]}')
    (c,) = discover(tmp_path)
    assert c["detail"] == "requests: 1"


def test_postman_refs_always_not_checked(tmp_path):
    # Even URL-bearing requests stay not_checked: variables and links
    # resolve inside Postman, never in this repo.
    _write(tmp_path, "u.postman_collection.json",
           '{"info": {"name": "U"}, "item": [{"request": '
           '{"url": "{{base}}/x", "header": [{"key": "A", "value": "1"}]}}]}')
    (c,) = discover(tmp_path)
    assert c["refs_status"] == "not_checked"


def test_postman_non_collection_json_not_indexed(tmp_path):
    # The basename alone is not enough: a .postman_collection.json without
    # the collection signature is not indexed.
    _write(tmp_path, "weird.postman_collection.json", '{"foo": 1}')
    _write(tmp_path, "list.postman_collection.json", "[1, 2, 3]")
    assert discover(tmp_path) == []


def test_postman_unparseable(tmp_path):
    _write(tmp_path, "broken.postman_collection.json", "{not json")
    c = discover(tmp_path)[0]
    assert c["kind"] == "postman"
    assert c["parse_status"] == "unparseable"
    assert c["refs_status"] == "not_checked"


def test_arbitrary_json_with_collection_shape_not_indexed(tmp_path):
    # Discovery is by canonical basename only; an arbitrary .json is never
    # a contract artifact, even when its bytes look like a collection.
    _write(tmp_path, "data/collection.json",
           '{"info": {"name": "X"}, "item": [{"request": {}}]}')
    assert discover(tmp_path) == []


def test_extra_source_postman_nonstandard_name(tmp_path):
    _write(tmp_path, "api/examples.json",
           '{"info": {"name": "Examples"}, "item": ['
           '{"name": "a", "request": {"method": "GET"}}, '
           '{"name": "b", "request": {"method": "POST"}}]}')
    (c,) = discover(tmp_path, extra_sources=[
        {"path": "api/examples.json", "kind": "postman"}])
    assert c["kind"] == "postman"
    assert c["parse_status"] == "ok"
    assert "Examples" in c["detail"] and "requests: 2" in c["detail"]


def test_extra_source_postman_without_signature_honest_entry(tmp_path):
    # A source explicitly declared postman that is not a collection gets an
    # honest diagnostic entry — never a silent drop or a mis-parse.
    _write(tmp_path, "api/not-a-collection.json", '{"endpoints": true}')
    (c,) = discover(tmp_path, extra_sources=[
        {"path": "api/not-a-collection.json", "kind": "postman"}])
    assert c["kind"] == "postman"
    assert c["parse_status"] == "unparseable"
    assert any("not a Postman collection" in d for d in c["diagnostics"])


def test_unknown_kind_diagnostic_lists_postman(tmp_path):
    _write(tmp_path, "api/x.json", '{"whatever": 1}')
    (c,) = discover(tmp_path, extra_sources=[
        {"path": "api/x.json", "kind": "grpc"}])
    assert any("postman" in d for d in c["diagnostics"])


def test_skip_blocks_postman_reading(tmp_path):
    _write(tmp_path, "secret/s.postman_collection.json",
           '{"info": {"name": "S"}, "item": [{"request": {}}]}')
    assert discover(tmp_path, skip=frozenset({"secret"})) == []
