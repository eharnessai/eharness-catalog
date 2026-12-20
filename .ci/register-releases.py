#!/usr/bin/env python3
# underscore-модуль для импорта из publish_operation (файл с дефисом не импортируемый)
"""CI-регистрация релизов в publishing API (spec 33 «Ingress», git/CI path).

Читает .generated/digests.txt (key<TAB>ref@sha256:...), для каждой записи
вызывает POST /v1/releases в JSON-режиме (source=git): без выгрузки байтов —
manifest_digest из OCI-рефа, content_digest — детерминированный sha256 tar
каталога артефакта, oci_quarantine_ref — реф из digests.txt.

Tenant приходит из JWT (секрет PUBLISHING_CI_JWT — pre-minted долгоживущий
токен CI-издателя платформенного tenant'а, aud == PUBLISHING_AUDIENCE);
в теле запроса tenant_id не передаётся вообще.

Идемпотентность (spec 33: «повтор того же артефакта — 200, другой артефакт
на том же ключе — 409»):
  * receipt .generated/published.json уже содержит key+manifest_digest →
    API не вызывается (локальная квитанция);
  * receipt содержит key+content_digest, но другой manifest_digest → тоже
    skip: контент тот же (детерминированный tar), дрейф OCI-дайджеста —
    шум пересборки (mtime чекаута), а не новый артефакт;
  * иначе вызов: 201/200 → запись в receipt; 409 → LOUD fail; сеть/5xx →
    retry с backoff, потом LOUD fail. Молчаливый пропуск запрещён.

permissions-каталоги пропускаются с ЯВНОЙ строкой в логе: у publishing API
v0 нет kind=permission — это не релизы, а объявления политик.

Прокси (E-017): urllib ходит через HTTP(S)_PROXY из окружения по умолчанию.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

# Строгие allowlists publishing API (services/publishing/main.py) — клиент
# проверяет тем же контрактом, чтобы 422 падал здесь, а не на сервере.
KINDS = ("skill", "plugin")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")

KIND_BY_SEGMENT = {"skills": "skill", "plugins": "plugin", "permissions": "permission"}

RETRY_ATTEMPTS = 4
RETRY_BACKOFF_SECONDS = 2.0


def fail(msg: str) -> "None":
    """LOUD failure — молчаливый пропуск запрещён (spec 33 «Ошибки и границы»)."""
    print(f"FAIL: {msg}", file=sys.stderr)
    raise SystemExit(1)


# ── kind из пути ──────────────────────────────────────────────────────────────


def kind_from_path(key: str) -> str:
    """skill|plugin|permission из ключа digests.txt (путь артефакта).

    permission — валидный сегмент каталога, но НЕ релизный kind API:
    вызывающий код пропускает его с явной строкой в логе.
    """
    parts = [p for p in key.strip("/").split("/") if p]
    for segment in parts:
        if segment in KIND_BY_SEGMENT:
            return KIND_BY_SEGMENT[segment]
    fail(f"не удалось определить kind из пути {key!r} (нет skills/plugins/permissions)")
    raise AssertionError  # unreachable


# ── digests.txt ───────────────────────────────────────────────────────────────


def parse_digests(path: Path) -> list[tuple[str, str]]:
    """key<TAB>ghcr.io/...@sha256:hex → [(key, ref)]; дубликат key — fail."""
    entries: dict[str, str] = {}
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.rstrip("\n")
            if not line.strip():
                continue
            if "\t" not in line or "@" not in line:
                fail(f"digests.txt:{lineno}: строка без TAB или без '@sha256:': {line!r}")
            key, ref = line.split("\t", 1)
            if key in entries:
                fail(f"digests.txt:{lineno}: дубликат ключа {key!r}")
            if not ref.rpartition("@")[2].startswith("sha256:"):
                fail(f"digests.txt:{lineno}: ref без sha256-дайджеста: {ref!r}")
            entries[key] = ref
    return sorted(entries.items())


def manifest_digest_of(ref: str) -> str:
    return ref.rpartition("@")[2]


# ── метаданные артефакта (name/version) ──────────────────────────────────────


def sanitize_name(raw: str) -> str:
    """К имени из метаданных/каталога: lowercase, недопустимое → '-'."""
    name = re.sub(r"[^a-z0-9._-]+", "-", raw.strip().lower())
    name = name.lstrip("._-")[:128]
    return name or "unnamed"


def _fallback_version() -> str:
    """Артефакт без version в метаданных: детерминированная версия по коммиту
    (тот же коммит → та же версия → идемпотентность не ломается)."""
    sha = os.environ.get("GITHUB_SHA") or ""
    if not sha:
        try:
            sha = os.popen("git rev-parse HEAD").read().strip()
        except OSError:
            sha = ""
    short = sha[:12] if sha else "nogit"
    return f"sha-{short}"


def read_skill_meta(dir_path: Path) -> tuple[str, str]:
    """SKILL.md frontmatter: name и version (metadata.version или version)."""
    import yaml  # PyYAML уже зависит gen-policy в этом же CI

    skill_md = dir_path / "SKILL.md"
    if not skill_md.is_file():
        fail(f"{dir_path}: нет SKILL.md (skills обязан иметь frontmatter)")
    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---"):
        fail(f"{skill_md}: нет frontmatter")
    try:
        fm = yaml.safe_load(text.split("---", 2)[1]) or {}
    except yaml.YAMLError as exc:
        fail(f"{skill_md}: frontmatter не парсится ({exc})")
        raise AssertionError  # unreachable
    if not isinstance(fm, dict):
        fail(f"{skill_md}: frontmatter не отображение")
    if fm.get("format_version") != 0:
        fail(f"{skill_md}: format_version: 0 обязателен для catalog format v0")
    name = fm.get("name")
    version = (fm.get("metadata") or {}).get("version") if isinstance(fm.get("metadata"), dict) else None
    version = version or fm.get("version")
    return (
        sanitize_name(str(name)) if name else sanitize_name(dir_path.name),
        str(version) if version else _fallback_version(),
    )


def read_plugin_meta(dir_path: Path) -> tuple[str, str]:
    """plugin.json (в корне или .claude-plugin/): name + version."""
    for candidate in (dir_path / ".claude-plugin" / "plugin.json", dir_path / "plugin.json"):
        if candidate.is_file():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                fail(f"{candidate}: не парсится ({exc})")
                raise AssertionError  # unreachable
            name = data.get("name")
            version = data.get("version")
            return (
                sanitize_name(str(name)) if name else sanitize_name(dir_path.name),
                str(version) if version else _fallback_version(),
            )
    fail(f"{dir_path}: нет plugin.json (ни в корне, ни в .claude-plugin/)")
    raise AssertionError  # unreachable


def read_meta(dir_path: Path, kind: str) -> tuple[str, str]:
    name, version = (read_skill_meta if kind == "skill" else read_plugin_meta)(dir_path)
    if not NAME_RE.match(name):
        fail(f"{dir_path}: name {name!r} не проходит allowlist API ({NAME_RE.pattern})")
    if not VERSION_RE.match(version):
        fail(f"{dir_path}: version {version!r} не проходит allowlist API ({VERSION_RE.pattern})")
    return name, version


# ── content_digest: детерминированный tar каталога (E-081) ───────────────────


def content_digest_of_dir(root: Path) -> str:
    """sha256 детерминированного tar каталога: сортировка по пути, mtime=0,
    uid/gid=0, права нормализованы. Пересборка того же контента (и даже с
    другими mtime файлов) даёт тот же дайджест."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                info = tarfile.TarInfo(rel)
                info.type = tarfile.SYMTYPE
                info.linkname = os.readlink(path)
                info.mode = 0o777
            elif path.is_dir():
                info = tarfile.TarInfo(rel)
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
            elif path.is_file():
                info = tarfile.TarInfo(rel)
                info.type = tarfile.REGTYPE
                info.size = path.stat().st_size
                info.mode = 0o644
            else:
                fail(f"{path}: нерегулярный файл в каталоге артефакта")
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            if path.is_file() and not path.is_symlink():
                with path.open("rb") as fh:
                    tar.addfile(info, fh)
            else:
                tar.addfile(info)
    return "sha256:" + hashlib.sha256(buf.getvalue()).hexdigest()


# ── receipt (.generated/published.json) ──────────────────────────────────────


def load_receipt(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail(f"{path}: битый JSON ({exc})")
        raise AssertionError  # unreachable
    if not isinstance(data, list):
        fail(f"{path}: ожидался JSON-массив квитанций")
    return data


def receipt_has(receipt: list[dict], key: str, field: str, value: str) -> bool:
    return any(e.get("key") == key and e.get(field) == value for e in receipt)


def merge_receipt(path: Path, entry: dict) -> None:
    receipt = load_receipt(path)
    receipt.append(entry)
    path.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ── distribution_scope: versioned TargetRef для UCP v2 ────────────────────────


def quarantine_repo_for(ci_tenant_id: str, artifact_name: str) -> str:
    import uuid
    tenant_id = str(uuid.UUID(ci_tenant_id))
    if not NAME_RE.match(artifact_name):
        fail(f"invalid artifact name for quarantine repository: {artifact_name!r}")
    return f"catalog/{tenant_id}/quarantine/{artifact_name}"


def distribution_scope_for_key(key: str) -> dict:
    """distribution_scope ЧИСТО из пути артефакта (изоляция v3, решение
    владельца 2026-11-19: карта tenants/orgs удалена — publishing API
    канонизирует из своей DB, единственный источник истины).

    platform/*, shared/*        → platform_distribution + targets=[] (API
                                  раскрывает во всех активных тенантов)
    tenants/<uuid>/...          → target tenant <uuid>
    tenants/<uuid>/orgs/<org>/… → multi-org selector {"org": "<id>"} — API
                                  резолвит в канонический org_uid при
                                  регистрации (fail-closed на неизвестном)
    """
    parts = [part for part in key.strip("/").split("/") if part]
    if parts and parts[0] in {"shared", "platform"}:
        return {"channel": "default", "platform_distribution": True, "targets": []}
    if len(parts) >= 3 and parts[0] == "tenants":
        tenant_id = parts[1]
        if "orgs" in parts:
            org_index = parts.index("orgs")
            if org_index + 1 >= len(parts):
                fail(f"{key}: org name отсутствует")
            targets = [{
                "version": 1,
                "tenant_id": tenant_id,
                "scope": {
                    "type": "extension",
                    "module": "multi-org",
                    "selector": {"org": parts[org_index + 1]},
                },
            }]
        else:
            targets = [{
                "version": 1,
                "tenant_id": tenant_id,
                "scope": {"type": "tenant"},
            }]
        return {"channel": "default", "platform_distribution": True, "targets": targets}
    fail(f"{key}: не удалось построить distribution_scope")
    raise AssertionError  # unreachable


# ── HTTP (POST /v1/releases, source=git) ─────────────────────────────────────


def post_json(url: str, token: str, payload: dict) -> tuple[int, bytes]:
    """Один POST. urllib ходит через HTTP(S)_PROXY из окружения (E-017)."""
    request = urllib.request.Request(
        url.rstrip("/") + "/v1/releases",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def register_release(
    api_url: str,
    token: str,
    payload: dict,
    *,
    attempts: int = RETRY_ATTEMPTS,
    backoff: float = RETRY_BACKOFF_SECONDS,
    sleep=time.sleep,
    post=post_json,
) -> dict:
    """POST с retry на сеть/5xx/429; 409 и прочие 4xx — LOUD fail сразу.

    Возвращает release-объект из ответа (id обязателен — receipt-сверка:
    «CI отработал» ≠ «запись создана», в квитанцию идёт release.id)."""
    last_error = ""
    for attempt in range(1, attempts + 1):
        try:
            status, body = post(api_url, token, payload)
        except urllib.error.HTTPError as exc:
            # ВАЖНО: HTTPError — подкласс URLError/OSError; без этой ветки
            # HTTP-ответ (409/422) ушёл бы в network-retry. HTTPError =
            # ответ получен → классифицируем по коду, как return-путь.
            status, body = exc.code, exc.read()
        except (urllib.error.URLError, OSError) as exc:
            last_error = f"network: {type(exc).__name__}: {exc}"
            status, body = None, b""
        if status in (200, 201):
            try:
                release = json.loads(body)
            except json.JSONDecodeError:
                fail(f"API вернул {status} без JSON: {body[:200]!r}")
                raise AssertionError  # unreachable
            if not release.get("id"):
                fail(f"API вернул {status} без release id (receipt-сверка невозможна): {body[:200]!r}")
                raise AssertionError  # unreachable
            return release
        if status == 409:
            detail = body.decode("utf-8", "replace")[:300]
            fail(
                f"409 conflict для {payload.get('kind')}/{payload.get('name')}/"
                f"{payload.get('version')}: тот же ключ с ДРУГИМ manifest_digest "
                f"(версия переиспользована другим артефактом?): {detail}"
            )
            raise AssertionError  # unreachable
        if status is not None and (500 <= status < 600 or status == 429):
            last_error = f"HTTP {status}: {body[:200].decode('utf-8', 'replace')}"
        elif status is not None:
            # 401/403/422 — клиентская ошибка, retry бессмысленен
            detail = body.decode("utf-8", "replace")[:300]
            fail(f"API отказал ({status}) для {payload.get('name')}: {detail}")
            raise AssertionError  # unreachable
        if attempt < attempts:
            wait = backoff * (2 ** (attempt - 1))
            print(f"WARN: попытка {attempt}/{attempts} не удалась ({last_error}); retry через {wait:.0f}s")
            sleep(wait)
    fail(f"publishing API недоступен после {attempts} попыток: {last_error}")
    raise AssertionError  # unreachable


# ── main ─────────────────────────────────────────────────────────────────────


def build_payload(repo_root: Path, key: str, ref: str,
                  version_override: str | None = None) -> dict | None:
    """Тело POST для ключа digests.txt; None = пропустить (loud, permissions)."""
    kind = kind_from_path(key)
    if kind == "permission":
        print(f"SKIP (не релиз): {key} — permissions не имеют kind в publishing API v0")
        return None
    dir_path = Path(key) if Path(key).is_absolute() else repo_root / key
    if not dir_path.is_dir():
        fail(f"{key}: каталог артефакта отсутствует в репозитории ({dir_path})")
    name, version = read_meta(dir_path, kind)
    if version_override is not None:
        version = version_override
    manifest_digest = manifest_digest_of(ref)
    if not DIGEST_RE.match(manifest_digest):
        fail(f"{key}: manifest_digest {manifest_digest!r} не sha256:<64 hex>")
    return {
        "source": "git",
        "kind": kind,
        "name": name,
        "version": version,
        "manifest_digest": manifest_digest,
        "content_digest": content_digest_of_dir(dir_path),
        "oci_quarantine_ref": ref,
        "source_sha": os.environ.get("SOURCE_SHA", ""),
        "distribution_scope": distribution_scope_for_key(key),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--digests", required=True, help="путь к digests.txt")
    parser.add_argument("--receipt", required=True, help="путь к published.json (создаётся при отсутствии)")
    parser.add_argument("--version-override", help="explicit version for restored current source")
    parser.add_argument("--repo-root", default=".", help="корень каталога артефактов")
    parser.add_argument("--attempts", type=int, default=RETRY_ATTEMPTS)
    args = parser.parse_args()

    api_url = os.environ.get("PUBLISHING_API_URL", "").strip()
    token = os.environ.get("PUBLISHING_CI_JWT", "").strip()
    if not api_url:
        fail("env PUBLISHING_API_URL не задан (repo var)")
    if not token:
        fail("env PUBLISHING_CI_JWT не задан (repo secret: pre-minted JWT CI-издателя)")

    entries = parse_digests(Path(args.digests))
    if not entries:
        fail(f"{args.digests}: пуст — регистрировать нечего, но это аномалия шага")
    receipt_path = Path(args.receipt)
    receipt = load_receipt(receipt_path)
    root = Path(args.repo_root)

    registered = skipped_receipt = skipped_permission = 0
    for key, ref in entries:
        payload = build_payload(root, key, ref, args.version_override)
        if payload is None:
            skipped_permission += 1
            continue
        if receipt_has(receipt, key, "manifest_digest", payload["manifest_digest"]):
            print(f"SKIP (receipt): {key} @ {payload['manifest_digest'][:19]}… уже зарегистрирован")
            skipped_receipt += 1
            continue
        if receipt_has(receipt, key, "content_digest", payload["content_digest"]):
            print(
                f"SKIP (receipt, контент): {key} — контент уже зарегистрирован под другим "
                f"manifest_digest (шум пересборки, bytes те же)"
            )
            skipped_receipt += 1
            continue
        release = register_release(api_url, token, payload, attempts=args.attempts)
        entry = {
            "key": key,
            "kind": payload["kind"],
            "name": payload["name"],
            "version": payload["version"],
            "manifest_digest": payload["manifest_digest"],
            "content_digest": payload["content_digest"],
            "release_id": release["id"],
            "artifact_id": release.get("artifact_id", ""),
            "registered_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        merge_receipt(receipt_path, entry)
        receipt = load_receipt(receipt_path)
        registered += 1
        print(f"REGISTERED: {key} → release {release['id']} ({entry['registered_at']})")

    print(
        f"итог: зарегистрировано {registered}, пропущено по receipt {skipped_receipt}, "
        f"permissions (не релизы) {skipped_permission}, всего ключей {len(entries)}"
    )


if __name__ == "__main__":
    main()
