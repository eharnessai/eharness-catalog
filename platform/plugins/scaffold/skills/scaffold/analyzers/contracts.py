"""Machine-readable contract inventory for contracts-map (slice E).

Contract-artifact-first: the scanner accepts published contract artifacts
(openapi/swagger files, ``.proto`` sources, GraphQL SDL documents, JSON
Schema files via the ``*.schema.json`` basename convention, Postman
Collections via the ``*.postman_collection.json`` basename convention, plus
non-standard-named files declared via profile ``contracts_sources``)
and never parses application code, guesses from routes, launches anything,
or follows network links. Statuses are honest and separate:
``parse_status`` (ok|unparseable) and ``refs_status``
(ok|missing|partial|not_checked) -- a resolved-looking answer is never
claimed for something that was not checked. Inventory level only: no
semantic validation, mirroring ``analyzers/scan.py`` which observes and
never decides.

Read boundary: prune-before-descend (``PRUNED_DIRS``), directory symlinks
are not followed, file symlinks and specs over the size cap are skipped
with diagnostics, per-file read errors become diagnostics instead of
crashing the scan or collapsing to "not found". ``skip`` (from human scan
exclusions) forbids *reading*: matching rel paths/dirs are excluded from
discovery entirely -- do-not-edit never conflates with do-not-read.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

import yaml

from .scan import PRUNED_DIRS

ANALYZER_VERSION = "0.1.0"

OPENAPI_NAMES = ("openapi.yaml", "openapi.yml", "openapi.json",
                 "swagger.yaml", "swagger.yml", "swagger.json")

MAX_SPEC_BYTES = 1024 * 1024        # 1 MiB per spec file
MAX_EXTERNAL_DOCS = 64              # external documents per specification
MAX_REF_HOPS = 16                   # $ref chain depth
MAX_WALK_FILES = 20_000

REF_KEY = "$ref"
REMOTE_SCHEMES = ("http://", "https://", "//")

PROTO_IMPORT_RE = re.compile(r'^import\s+(?:public\s+|weak\s+)?"([^"]+)"\s*;')
PROTO_SERVICE_RE = re.compile(r'^service\s+([A-Za-z_][\w.]*)')
PROTO_MESSAGE_RE = re.compile(r'^message\s+[A-Za-z_][\w.]*')

# Lexical classifier lexicon: first word decides the class. Comments are
# stripped first, so a commented-out construct never defines the class.
GRAPHQL_TYPE_SYSTEM = frozenset(
    {"type", "schema", "extend", "scalar", "enum", "input", "interface",
     "union", "directive"})
GRAPHQL_EXECUTABLE = frozenset(
    {"query", "mutation", "subscription", "fragment"})
GRAPHQL_NAME_RE = re.compile(r'[A-Za-z_][\w]*')


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _esc(text: str) -> str:
    """Untrusted repo string -> bounded single-line fragment.

    Markdown escaping (pipes) happens once, at render time
    (``generators.render._md_cell``); here the fragment is only flattened
    to one line and length-bounded so no repo string can blow up a cell.
    """
    return text.replace("\n", " ").strip()[:80]


def _is_skipped(rel: str, skip: frozenset[str]) -> bool:
    """True when rel is, or lives under, a skip entry (forbidden to read)."""
    for entry in skip:
        entry = entry.strip("/")
        if rel == entry or rel.startswith(entry + "/"):
            return True
    return False


def _read_spec(path: Path, diagnostics: list[str]) -> bytes | None:
    """Read boundary: size cap, file symlink skip, errors -> diagnostics.

    Reads at most one byte beyond the cap so an oversized file never lands
    fully in memory. Returns None when the spec must not be parsed; the
    caller still records an inventory entry carrying the diagnostics.
    """
    try:
        if path.is_symlink():
            diagnostics.append("file symlink skipped (read boundary)")
            return None
        with open(path, "rb") as fh:
            data = fh.read(MAX_SPEC_BYTES + 1)
    except OSError as exc:
        diagnostics.append(f"read error: {exc.strerror or exc}")
        return None
    if len(data) > MAX_SPEC_BYTES:
        diagnostics.append(
            f"spec exceeds the {MAX_SPEC_BYTES // (1024 * 1024)} MiB read cap — not parsed")
        return None
    return data


def _walk_pointer(doc: object, pointer: str) -> bool:
    """True when the JSON pointer resolves inside doc.

    Accepts ``#/a/b``, ``/a/b`` or ``a/b`` — the fragment after ``#`` in an
    external ref arrives with the leading ``/`` intact.
    """
    node = doc
    parts = [p for p in pointer.lstrip("#").split("/") if p]
    if not parts:
        return isinstance(doc, (dict, list))
    for part in parts:
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def _parse_json_or_yaml(data: bytes, is_json: bool) -> object:
    if is_json:
        return json.loads(data)
    return yaml.safe_load(data)


def _resolve_refs(doc: dict, path: Path, root: Path, diagnostics: list[str],
                  skip: frozenset[str] = frozenset()) -> str:
    """ok | missing | partial | not_checked. Cycle-safe, with limits.

    ``missing`` dominates (a link that does not resolve is the strongest
    finding), then ``partial`` (external file/fragment problems), then
    ``not_checked`` (remote, out-of-root, skip-listed, limit hits) -- only
    when every encountered ref checked out is the result ``ok``. Each
    ``#/`` ref is resolved against the document it appears in (external
    documents resolve locally, never against the root spec). Cycles are
    recorded as diagnostics, never errors; remote refs are never fetched;
    skip-listed targets are never read.
    """
    counts = {"missing": 0, "partial": 0, "not_checked": 0}
    ext_docs: dict[Path, object] = {}
    seen_refs: set[tuple[str, str]] = set()
    root_resolved = root.resolve()

    def _note(bucket: str, message: str) -> None:
        counts[bucket] += 1
        diagnostics.append(message)

    def _collect(node: object, base: Path, hops: int, current: object,
                 doc_path: Path, stack: tuple) -> None:
        if hops > MAX_REF_HOPS:
            _note("not_checked",
                  f"$ref chain deeper than {MAX_REF_HOPS} hops — remaining refs not_checked")
            return
        if isinstance(node, dict):
            for key, value in node.items():
                if key == REF_KEY and isinstance(value, str):
                    _check_ref(value, base, hops, current, doc_path, stack)
                else:
                    _collect(value, base, hops, current, doc_path, stack)
        elif isinstance(node, list):
            for value in node:
                _collect(value, base, hops, current, doc_path, stack)

    def _check_ref(ref: str, base: Path, hops: int, current: object,
                   doc_path: Path, stack: tuple) -> None:
        # Dedup by document identity (containing document path + ref), not
        # by directory: two documents in the same directory share `base`,
        # and an identical ref string there is a different check per
        # document. Cycles are tracked separately via the path stack.
        cache_key = (str(doc_path), ref)
        if cache_key in stack:
            diagnostics.append(f"cyclic $ref recorded, not an error: {ref}")
            return
        if cache_key in seen_refs:
            diagnostics.append(f"ref already checked (deduplicated): {ref}")
            return
        seen_refs.add(cache_key)
        if ref.startswith("#/"):
            if not _walk_pointer(current, ref):
                _note("missing", f"local ref not found: {ref}")
            return
        if ref.startswith("#"):
            _note("not_checked", f"non-pointer local ref not checked: {ref}")
            return
        if ref.startswith(REMOTE_SCHEMES):
            _note("not_checked", f"remote ref not fetched (not_checked): {ref}")
            return
        file_part, _, frag = ref.partition("#")
        # Symlink check must run on the pre-resolve path: resolve()
        # canonicalizes symlinks and would hide them from the read boundary.
        target = base / file_part
        if target.is_symlink():
            _note("not_checked", f"file symlink skipped (read boundary): {ref}")
            return
        resolved = target.resolve()
        if not resolved.is_relative_to(root_resolved):
            _note("not_checked", f"ref escapes repo root (not_checked): {ref}")
            return
        if not resolved.is_file():
            _note("missing", f"external ref file not found: {ref}")
            return
        if _is_skipped(resolved.relative_to(root_resolved).as_posix(), skip):
            _note("not_checked",
                  f"ref target inside skip-listed zone — not read: {ref}")
            return
        if resolved in ext_docs:
            ext = ext_docs[resolved]
        else:
            if len(ext_docs) >= MAX_EXTERNAL_DOCS:
                _note("not_checked",
                      f"more than {MAX_EXTERNAL_DOCS} external documents — remaining refs not_checked")
                return
            # External documents go through the same read boundary as the
            # root spec: size cap, symlink skip, read errors -> diagnostics.
            data = _read_spec(resolved, diagnostics)
            if data is None:
                ext = None
                ext_docs[resolved] = None
                _note("not_checked",
                      f"external ref file not read (see diagnostics above): {ref}")
            else:
                try:
                    ext = _parse_json_or_yaml(data, resolved.suffix == ".json")
                except Exception:
                    ext = None
                    _note("partial", f"external ref file unparseable: {ref}")
                ext_docs[resolved] = ext
        if isinstance(ext, dict) and frag and not _walk_pointer(ext, frag):
            _note("partial", f"external fragment not found: {ref}")
        if ext is not None:
            # Follow refs nested in the external document against the
            # external document itself; the depth limit counts $ref hops,
            # not YAML nesting, so deep-but-refless documents never trip it.
            _collect(ext, resolved.parent, hops + 1, ext, resolved,
                     stack + (cache_key,))

    _collect(doc, path.parent, 0, doc, path.resolve(), ())
    if counts["missing"]:
        return "missing"
    if counts["partial"]:
        return "partial"
    if counts["not_checked"]:
        return "not_checked"
    return "ok"


def _unreadable(rel: str, kind: str, diagnostics: list[str]) -> dict:
    """Inventory entry for a spec that could not be read (symlink/oversize/error)."""
    return {"kind": kind, "path": rel, "role": "artifact",
            "parse_status": "unparseable", "refs_status": "not_checked",
            "sha256": "", "detail": "", "diagnostics": diagnostics}


def _entry(root: Path, path: Path, rel: str, kind: str,
           data: bytes | None, diagnostics: list[str],
           skip: frozenset[str] = frozenset()) -> dict:
    if data is None:
        return _unreadable(rel, kind, diagnostics)
    try:
        doc = json.loads(data) if path.suffix == ".json" else yaml.safe_load(data)
        if not isinstance(doc, dict) or not ({"openapi", "swagger"} & doc.keys()):
            raise ValueError("no openapi/swagger root key")
        version = doc.get("openapi") or doc.get("swagger")
        if isinstance(version, str) and version.startswith("3.1"):
            diagnostics.append(
                "OpenAPI 3.1: base URI/$id resolution not performed — refs checked as-is")
    except Exception as exc:
        return {"kind": kind, "path": rel, "role": "artifact",
                "parse_status": "unparseable", "refs_status": "not_checked",
                "sha256": _sha256(data), "detail": "",
                "diagnostics": diagnostics + [f"unparseable: {exc}"]}
    try:
        refs_status = _resolve_refs(doc, path, root, diagnostics, skip=skip)
    except RecursionError:
        refs_status = "not_checked"
        diagnostics.append("document nesting too deep — refs not_checked")
    n_paths = len(doc.get("paths") or {})
    title = (doc.get("info") or {}).get("title") or ""
    detail = _esc(f"{title}; paths: {n_paths}" if title else f"paths: {n_paths}")
    return {"kind": kind, "path": rel, "role": "artifact",
            "parse_status": "ok", "refs_status": refs_status,
            "sha256": _sha256(data), "detail": detail,
            "diagnostics": diagnostics}


def _proto_entry(root: Path, path: Path, rel: str, data: bytes) -> dict:
    """Token-aware proto inventory: imports (public/weak), services, messages.

    Formatting-agnostic (regex on stripped lines, ``//`` comments removed
    outside string literals). Imports resolve against candidate roots: the
    chain of the file's parent directories up to the repo root, first
    candidate where the target exists wins (a simplification of
    ``protoc -I``). Unresolved imports mean ``not_checked`` -- protoc/Buf is
    never run, so no resolved-looking answer is claimed.
    """
    diagnostics: list[str] = []
    services: list[str] = []
    imports: list[str] = []
    messages = 0
    for raw in data.decode("utf-8", errors="replace").splitlines():
        line = _strip_line_comment(raw).strip()
        if not line:
            continue
        m = PROTO_IMPORT_RE.match(line)
        if m:
            imports.append(m.group(1))
            continue
        svc = PROTO_SERVICE_RE.match(line)
        if svc:
            services.append(svc.group(1))
            continue
        if PROTO_MESSAGE_RE.match(line):
            messages += 1

    # Candidate roots: the chain of the file's parent directories that lie
    # at or below the repo root (a simplification of protoc -I). Nothing
    # above the root is ever a candidate, so an import that only resolves
    # outside the repo stays honestly not_checked.
    candidates = [p for p in path.parents if p == root or root in p.parents]
    unresolved = [imp for imp in imports
                  if not any((candidate / imp).is_file()
                             for candidate in candidates)]
    if not imports or unresolved:
        # Nothing to check, or a candidate root cannot cover an import:
        # protoc/Buf is not run, so the honest status is not_checked.
        refs_status = "not_checked"
        for imp in unresolved:
            diagnostics.append(
                f"import not resolved against any candidate root (not_checked): {imp}")
    else:
        refs_status = "ok"
    detail = _esc(f"services: {', '.join(services) or '-'}; messages: {messages}")
    return {"kind": "proto", "path": rel, "role": "artifact", "parse_status": "ok",
            "refs_status": refs_status, "sha256": _sha256(data),
            "detail": detail, "diagnostics": diagnostics}


def _strip_line_comment(line: str) -> str:
    """Remove a trailing ``//`` comment, ignoring ``//`` inside a string."""
    in_string = False
    for i in range(len(line) - 1):
        ch = line[i]
        if ch == '"':
            in_string = not in_string
        elif ch == "/" and line[i + 1] == "/" and not in_string:
            return line[:i]
    return line


def _graphql_entry(root: Path, path: Path, rel: str, data: bytes) -> dict | None:
    """Lexical GraphQL classification; None when nothing to index.

    Comments are stripped first so they never define the document class.
    Type-system-only documents are indexed as SDL; executable-only
    documents (queries/mutations/fragments -- client side) are not indexed;
    a mixed document is indexed with a diagnostic. Full schema assembly is
    out of scope, so refs_status is always ``not_checked``. Constructs
    outside the known lexicon become diagnostics instead of guesses.
    """
    diagnostics: list[str] = []
    is_type_system = is_executable = False
    types = 0
    for raw in data.decode("utf-8", errors="replace").splitlines():
        code = raw.split("#", 1)[0].strip()
        if not code:
            continue
        m = GRAPHQL_NAME_RE.match(code)
        if not m:
            continue  # punctuation/braces are not lexicon
        word = m.group(0)
        if word in GRAPHQL_TYPE_SYSTEM:
            is_type_system = True
            if word == "type":
                types += 1
        elif word in GRAPHQL_EXECUTABLE:
            if code[m.end():].lstrip().startswith(":"):
                # `query: Root` inside a schema block is an operation-type
                # mapping (type-system), not an executable operation.
                is_type_system = True
            else:
                is_executable = True
        else:
            diagnostics.append(f"unrecognized GraphQL construct ignored: {code[:40]}")
    if not is_type_system:
        # Executable-only (client queries/fragments) or empty of lexicon:
        # neither is a schema artifact — not indexed.
        return None
    if is_type_system and is_executable:
        diagnostics.append("mixed document: type-system and executable definitions")
    return {"kind": "graphql", "path": rel, "role": "artifact", "parse_status": "ok",
            "refs_status": "not_checked",  # full schema assembly — out of slice E
            "sha256": _sha256(data), "detail": _esc(f"types: {types}"),
            "diagnostics": diagnostics}


def _json_schema_entry(root: Path, path: Path, rel: str, data: bytes | None,
                       diagnostics: list[str],
                       skip: frozenset[str] = frozenset()) -> dict:
    """JSON Schema inventory (slice E2): data schemas, not endpoints.

    ``parse_status`` ok = valid JSON *object*; broken JSON or a non-object
    root (array/scalar is not a schema document) stays ``unparseable``.
    ``$ref`` goes through the same resolver as OpenAPI: local ``#/...``
    pointers walk the containing document, relative file refs are read
    through the same read boundary, remote refs are never fetched
    (``not_checked``), cycles are diagnostics. ``detail`` is title plus
    the top-level ``properties`` count only -- no semantic validation.
    """
    if data is None:
        return _unreadable(rel, "json-schema", diagnostics)
    try:
        doc = json.loads(data)
    except Exception as exc:
        return {"kind": "json-schema", "path": rel, "role": "artifact",
                "parse_status": "unparseable", "refs_status": "not_checked",
                "sha256": _sha256(data), "detail": "",
                "diagnostics": diagnostics + [f"unparseable: {exc}"]}
    if not isinstance(doc, dict):
        return {"kind": "json-schema", "path": rel, "role": "artifact",
                "parse_status": "unparseable", "refs_status": "not_checked",
                "sha256": _sha256(data), "detail": "",
                "diagnostics": diagnostics
                + ["root is not a JSON object — not indexed as a schema"]}
    try:
        refs_status = _resolve_refs(doc, path, root, diagnostics, skip=skip)
    except RecursionError:
        refs_status = "not_checked"
        diagnostics.append("document nesting too deep — refs not_checked")
    title = doc.get("title") or ""
    n_props = len(doc.get("properties") or {})
    detail = _esc(f"{title}; properties: {n_props}"
                  if title else f"properties: {n_props}")
    return {"kind": "json-schema", "path": rel, "role": "artifact",
            "parse_status": "ok", "refs_status": refs_status,
            "sha256": _sha256(data), "detail": detail,
            "diagnostics": diagnostics}


POSTMAN_SUFFIX = ".postman_collection.json"
POSTMAN_SCHEMA_MARK = "postman.com/json/collection"


def _count_requests(items: object) -> int:
    """Leaf-request count: entries carrying a ``request`` key, recursively.

    Folders nest via ``item``; the count is over the whole forest, depth
    is bounded by the document itself (json.loads already capped nesting).
    """
    if not isinstance(items, list):
        return 0
    n = 0
    for entry in items:
        if isinstance(entry, dict):
            if "request" in entry:
                n += 1
            n += _count_requests(entry.get("item"))
    return n


def _postman_entry(root: Path, path: Path, rel: str,
                   data: bytes | None, diagnostics: list[str]) -> dict | None:
    """Postman Collection inventory (slice E3): examples, not endpoints.

    ``parse_status`` ok = valid JSON object with the collection signature:
    ``info.schema`` containing the postman.com collection schema URL, or a
    top-level ``item`` array. Anything else is not a collection -- ``None``
    (discovery: not indexed; explicit source: honest diagnostic entry).
    ``refs_status`` is always ``not_checked``: Postman variables and links
    resolve inside Postman, never in this repo. ``detail`` is the escaped
    collection name plus the leaf-request count -- no semantic validation.
    """
    if data is None:
        return _unreadable(rel, "postman", diagnostics)
    try:
        doc = json.loads(data)
    except Exception as exc:
        return {"kind": "postman", "path": rel, "role": "artifact",
                "parse_status": "unparseable", "refs_status": "not_checked",
                "sha256": _sha256(data), "detail": "",
                "diagnostics": diagnostics + [f"unparseable: {exc}"]}
    info = doc.get("info") if isinstance(doc, dict) else None
    schema = info.get("schema") if isinstance(info, dict) else None
    is_collection = (
        isinstance(doc, dict)
        and (isinstance(schema, str) and POSTMAN_SCHEMA_MARK in schema
             or isinstance(doc.get("item"), list)))
    if not is_collection:
        return None
    name = info.get("name") if isinstance(info, dict) else ""
    n_requests = _count_requests(doc.get("item"))
    detail = _esc(f"{name}; requests: {n_requests}"
                  if name else f"requests: {n_requests}")
    return {"kind": "postman", "path": rel, "role": "artifact",
            "parse_status": "ok", "refs_status": "not_checked",
            "sha256": _sha256(data), "detail": detail,
            "diagnostics": diagnostics}


def _undeclared(rel: str, kind: str, data: bytes | None,
                diagnostics: list[str], note: str) -> dict:
    """Honest inventory entry for a declared source that was not parsed as
    its declared family (unknown kind, or GraphQL with no type-system
    definitions): parse_status stays in the fixed vocabulary, the reason
    lives in diagnostics, refs stay not_checked."""
    return {"kind": kind, "path": rel, "role": "artifact",
            "parse_status": "unparseable", "refs_status": "not_checked",
            "sha256": _sha256(data) if data is not None else "",
            "detail": "", "diagnostics": diagnostics + [note]}


def discover(root: Path, extra_sources: list[dict] | None = None,
             skip: frozenset[str] = frozenset()) -> list[dict]:
    """Inventory contract artifacts inside the supported scope of ``root``.

    ``extra_sources`` ([{"path": rel, "kind": ...}]) adds explicit sources
    with non-standard names from the profile's ``contracts_sources``; the
    declared ``kind`` picks the family (openapi | proto | graphql |
    json-schema | postman) instead of assuming OpenAPI from the bytes.
    An unknown kind — or a GraphQL document with no type-system
    definitions — yields
    an honest diagnostic entry, never a silent drop or an OpenAPI
    mis-parse. ``skip`` lists rel paths/dirs where reading is forbidden
    (human scan exclusions) -- matches are excluded from discovery
    entirely, before any read attempt. Never raises: per-file problems
    become diagnostics. A walk truncated at ``MAX_WALK_FILES`` is reported
    as a synthetic kind-``inventory`` marker entry — never silently.
    """
    contracts: list[dict] = []
    seen: set[str] = set()
    files = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in PRUNED_DIRS and not (Path(dirpath) / d).is_symlink())
        for name in sorted(filenames):
            files += 1
            if files > MAX_WALK_FILES:
                # Truncation must be visible: a silent stop here could cut
                # the walk before a spec was seen and let the map render a
                # false contract_not_found. The synthetic kind-"inventory"
                # entry is the marker channel — the renderer turns it into
                # a diagnostics note, not a table row.
                marker = (f"обход ограничен {MAX_WALK_FILES} файлами — "
                          "инвентаризация может быть неполной")
                contracts.append({
                    "kind": "inventory", "path": "",
                    "parse_status": "ok", "refs_status": "not_checked",
                    "sha256": "", "detail": marker,
                    "diagnostics": [marker]})
                return contracts
            path = Path(dirpath) / name
            is_openapi = name.lower() in OPENAPI_NAMES
            is_proto = path.suffix == ".proto"
            is_graphql = path.suffix in (".graphql", ".graphqls")
            # Basename convention, case-sensitive suffix (slice E2 ruling):
            # `*.schema.json` is the established JSON Schema convention;
            # arbitrary .json is never a contract artifact.
            is_json_schema = name.endswith(".schema.json")
            # Canonical Postman naming (case-sensitive suffix, slice E3);
            # like *.schema.json, arbitrary .json is never auto-discovered.
            is_postman = name.endswith(POSTMAN_SUFFIX)
            if not (is_openapi or is_proto or is_graphql or is_json_schema
                    or is_postman):
                continue
            rel = path.relative_to(root).as_posix()
            if _is_skipped(rel, skip):
                continue
            seen.add(rel)
            diagnostics: list[str] = []
            data = _read_spec(path, diagnostics)
            if is_openapi:
                contracts.append(_entry(root, path, rel, "openapi", data,
                                        diagnostics, skip=skip))
            elif is_proto:
                if data is None:
                    contracts.append(_unreadable(rel, "proto", diagnostics))
                else:
                    contracts.append(_proto_entry(root, path, rel, data))
            elif is_json_schema:
                contracts.append(_json_schema_entry(
                    root, path, rel, data, diagnostics, skip=skip))
            elif is_postman:
                if data is None:
                    contracts.append(_unreadable(rel, "postman", diagnostics))
                else:
                    entry = _postman_entry(root, path, rel, data, diagnostics)
                    if entry is not None:
                        contracts.append(entry)
            else:
                if data is not None:
                    entry = _graphql_entry(root, path, rel, data)
                    if entry is not None:
                        contracts.append(entry)
    for src in extra_sources or []:
        rel = src["path"]
        if rel in seen or _is_skipped(rel, skip):
            continue
        path = root / rel
        if not path.is_file():
            continue
        kind = src.get("kind", "openapi")
        diagnostics = []
        data = _read_spec(path, diagnostics)
        if kind == "proto":
            if data is None:
                contracts.append(_unreadable(rel, "proto", diagnostics))
            else:
                contracts.append(_proto_entry(root, path, rel, data))
        elif kind == "graphql":
            if data is None:
                contracts.append(_unreadable(rel, "graphql", diagnostics))
                continue
            entry = _graphql_entry(root, path, rel, data)
            if entry is None:
                contracts.append(_undeclared(
                    rel, "graphql", data, diagnostics,
                    "declared graphql source has no type-system definitions "
                    "— not indexed as schema"))
            else:
                contracts.append(entry)
        elif kind == "json-schema":
            contracts.append(_json_schema_entry(
                root, path, rel, data, diagnostics, skip=skip))
        elif kind == "postman":
            if data is None:
                contracts.append(_unreadable(rel, "postman", diagnostics))
                continue
            entry = _postman_entry(root, path, rel, data, diagnostics)
            if entry is None:
                contracts.append(_undeclared(
                    rel, "postman", data, diagnostics,
                    "declared postman source is not a Postman collection "
                    "(no info.schema signature, no top-level item array) "
                    "— not indexed"))
            else:
                contracts.append(entry)
        elif kind == "openapi":
            contracts.append(_entry(root, path, rel, "openapi",
                                    data, diagnostics, skip=skip))
        else:
            contracts.append(_undeclared(
                rel, str(kind), data, diagnostics,
                f"unknown contract kind: {kind} — not parsed (supported: "
                "openapi | proto | graphql | json-schema | postman)"))
    return contracts
