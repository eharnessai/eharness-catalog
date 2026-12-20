# scaffold: generated v0.4.1 from check-scaffold.py.j2; ручные правки обнаруживаются на update
# single-source: этот файл — источник по CI-проверке сгенерированного слоя: живые ссылки навигации, резолв команд профиля, неизменность файлов манифеста
"""CI-проверка сгенерированного слоя скаффолдинга (T15).

Генерируется скиллом scaffold, руками не править — правка обнаружится
сравнением sha256 с манифестом. Проверяет пять вещей:

1. ссылки навигации из AGENTS.md / .scaffold/navigation-snippet.md ведут
   на существующие файлы или каталоги (секции `## Navigation` и `## Skills`;
   markdown-ссылки и пункт-строки «- `path` — …»; prose и упоминания в тексте
   не проверяются — рукописная навигация не даёт ложных FAIL);
2. команды профиля (stack.commands.*) резолвятся: одиночный токен — бинарь
   в PATH; `make target` — таргет ищется в Makefile (если Makefile есть,
   иначе проверяется сам бинарь make);
3. sha256 каждого файла из манифеста совпадает с записью — не совпал =
   «правлен руками» (скрипт только репортит, ничего не чинит);
4. целостность реестра evidence (при `process.claims_require_evidence`):
   log_path существует, CONFIRMED-запись имеет exit_code и input_version,
   input_version с отпечатком коммита не отстаёт от HEAD;
5. сниппеты харнессов (`.scaffold/harness/<harness>.md`) сверены с
   конфигами: обязательность задаёт `harness_enforcement` профиля,
   сравниваются только управляемые значения из сниппета; конфиг парсится
   как строгий JSON. Совпадение сниппета подтверждает конфигурацию,
   а не фактическое поведение харнесса.

Границы: только stdlib, только локальные файлы, без сети; контент репы —
данные для проверки, ничего из репы не исполняется. Непарсимое/опасное
(структуры вне диалекта safe_dump, пути за пределами репы) — громкий FAIL
с внятным сообщением, не тихий пропуск проверки. Запуск из корня репы:

    python3 -I .scaffold/check-scaffold.py [--local]

`--local` дополнительно читает пользовательские конфиги (профиль DSH
`~/.dsh/profiles/*/cordis.patch.yml`); без него репозиторный CI не
заявляет, что проверил настройки рабочих станций.

Exit code: 0 — все проверки зелёные, 1 — есть проваленные (каждая
проваленная проверка напечатана человекочитаемой строкой).
"""

import hashlib
import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENTS_MD = ROOT / "AGENTS.md"
PROFILE = ROOT / ".scaffold/scaffold.profile.yaml"
MANIFEST = ROOT / ".scaffold/scaffold.manifest.yaml"
NAV_SNIPPET = ROOT / ".scaffold/navigation-snippet.md"
MAKEFILE = ROOT / "Makefile"

# Пути харнесс-сниппетов и их репозиторных конфигов — константы скилла
# (generators.harness), вшитые при рендере: скрипт не импортирует пакет
# скилла (stdlib-only, `python3 -I`). У dsh репозиторного конфига нет —
# его конфиг, профиль пользователя, проверяется только с --local.
CONFIG_PATH = {"claude-code": ".claude/settings.json", "opencode": "opencode.json", "kilo": ".kilo/kilo.jsonc"}
SNIPPET_DIR = ".scaffold/harness"
# Какие возможности могут появиться в сниппете харнесса (доставка snippet
# по таблице возможностей + исключение opencode lead_no_write — тот же
# гейт, что у рендера сниппетов).
SNIPPET_CAPABILITIES = {"claude-code": ["path_deny", "stop_hook"], "opencode": ["path_deny", "lead_no_write"], "kilo": ["path_deny"], "dsh": ["stop_hook"]}

CHECK_TITLES = {
    "links": "ссылки навигации",
    "commands": "команды профиля",
    "manifest": "файлы манифеста",
    "evidence": "реестр evidence",
    "snippets": "сниппеты харнессов",
}

failures = []

# Сколько фрагментов сниппетов реально сверено со значениями конфига:
# OK-строка не должна заявлять проверку, которой не было (профиль без
# harnesses / dsh без --local — сравнений ноль).
snippets_compared = 0


def fail(check, message):
    failures.append((check, message))


def _unsafe_rel(path):
    """Путь, который нельзя статать от корня репы: absolute или с `..`."""
    return path.startswith("/") or ".." in path.split("/")


# ── mini-YAML reader ─────────────────────────────────────────────────────────
# Скрипт обязан быть stdlib-only (запуск python3 -I в CI), а профиль и
# манифест пишет yaml.safe_dump — детерминированный ограниченный диалект.
# Ниже ровно то, что нужно, чтобы его прочитать: вложенные маппинги по
# отступам, списки словарей, plain/quoted скаляры (включая многострочные кавычковые
# фолды safe_dump), block-скаляры. Всё, что вне диалекта
# (flow-style, якоря, незакрытые кавычки), — ProfileParseError, fail loud.


class ProfileParseError(ValueError):
    """Профиль/манифест не читается мини-ридером — проверка падает громко."""


def _indent(line):
    return len(line) - len(line.lstrip())


def _split_kv(stripped):
    """`key: value` -> (key, value); value None = вложенный блок."""
    i = stripped.find(":")
    if i < 0:
        return None
    key = stripped[:i].rstrip()
    if not key or " " in key.strip("`"):
        return None
    rest = stripped[i + 1:].strip()
    return key, (rest or None)


def _unquote(value):
    """Снять кавычки safe_dump: 'a''b' и "a\\"b"."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        inner = value[1:-1]
        if value[0] == "'":
            return inner.replace("''", "'")
        out = []
        i = 0
        escapes = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}
        while i < len(inner):
            if inner[i] == "\\" and i + 1 < len(inner):
                out.append(escapes.get(inner[i + 1], "\\" + inner[i + 1]))
                i += 2
            else:
                out.append(inner[i])
                i += 1
        return "".join(out)
    return value


_BLOCK_SCALAR_RE = re.compile(r"^[|>][0-9+-]*$")


def _quoted_closed(text, quote):
    """Закрыт ли quoted-скаляр: `''` внутри single-quoted — экранирование,
    `\\"` внутри double-quoted — тоже."""
    i = 1
    while i < len(text):
        ch = text[i]
        if quote == "'" and ch == "'":
            if i + 1 < len(text) and text[i + 1] == "'":
                i += 2
                continue
            return True
        if quote == '"' and ch == "\\":
            i += 2
            continue
        if ch == quote:
            return True
        i += 1
    return False


def _fold_quoted(text, quote):
    """Фолдинг содержимого quoted-скаляра по YAML: одиночный перенос —
    пробел, пустая строка — сохранённый перевод строки."""
    parts = _unquote(text).split("\n")
    result = parts[0].strip()
    for part in parts[1:]:
        part = part.strip()
        if part == "":
            result += "\n"
        elif result.endswith("\n") or result == "":
            result += part
        else:
            result += " " + part
    return result


def _read_quoted(lines, i, first):
    """Quoted-скаляр, возможно перенесённый safe_dump на следующие строки
    (многострочное значение: пустая строка = сохранённый перевод строки).
    Собирает строки до закрывающей кавычки; не нашли — fail loud."""
    collected = [first]
    quote = first[0]
    joined = first
    while not _quoted_closed(joined, quote):
        if i >= len(lines):
            raise ProfileParseError(
                "значение в кавычках не закрылось до конца файла"
            )
        collected.append(lines[i].strip())
        joined = "\n".join(collected)
        i += 1
    return _fold_quoted(joined, quote), i


def _read_folded(lines, i, indent, first):
    """Plain-скаляр с продолжениями: safe_dump переносит длинные значения
    глубже отступа ключа; YAML фолдит их в пробел."""
    parts = [first]
    while i < len(lines) and lines[i].strip() and _indent(lines[i]) > indent:
        parts.append(lines[i].strip())
        i += 1
    return _unquote(" ".join(parts)), i


def _read_block_scalar(lines, i, indent, indicator):
    """Block-скаляр (`|`/`>` с индикаторами чомпинга/отступа)."""
    body = []
    while i < len(lines):
        raw = lines[i]
        if raw.strip() and _indent(raw) <= indent:
            break
        body.append(raw)
        i += 1
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()
    content_indent = min((_indent(l) for l in body if l.strip()), default=indent)
    text = "\n".join(
        line[content_indent:] if line.strip() else "" for line in body
    )
    if indicator.startswith(">"):
        text = " ".join(part for part in text.split("\n") if part)
    if not indicator.endswith("-"):
        text += "\n"
    return text, i


def _mapping_pairs(lines, i, indent):
    """Пары `key: value` ровно на отступе `indent`, до dedent'а ниже.
    Вложенные блоки пропускаются (их пары — глубже); flow-style — fail loud."""
    pairs = {}
    while i < len(lines):
        raw = lines[i]
        if not raw.strip() or raw.lstrip().startswith("#"):
            i += 1
            continue
        cur = _indent(raw)
        if cur < indent:
            break
        if cur > indent:
            i += 1
            continue
        stripped = raw.strip()
        if stripped.startswith("- "):
            i += 1
            continue
        if stripped[0] in "[{":
            raise ProfileParseError(
                f"неподдерживаемый flow-style: {stripped[:40]}"
            )
        kv = _split_kv(stripped)
        if kv is None:
            i += 1
            continue
        key, value = kv
        i += 1
        if value is None:
            continue
        if _BLOCK_SCALAR_RE.match(value):
            value, i = _read_block_scalar(lines, i, indent, value)
        elif value[0] in "'\"":
            value, i = _read_quoted(lines, i, value)
        else:
            value, i = _read_folded(lines, i, indent, value)
        pairs[key] = value
    return pairs, i


def _yaml_lines(path):
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None


def _profile_commands(path):
    """stack.commands профиля: dict имя -> команда-строка.

    Бросает ProfileParseError, если профиль не читается, секции stack /
    stack.commands нет или блок записан вне диалекта мини-ридера
    (flow-style, якоря) — проверки команд не пропускаются тихо."""
    lines = _yaml_lines(path)
    if lines is None:
        raise ProfileParseError(f"{path.name}: профиль не читается — сначала init")
    stack_start = None
    for i, raw in enumerate(lines):
        if raw.strip() == "stack:" and _indent(raw) == 0:
            stack_start = i
            break
    if stack_start is None:
        raise ProfileParseError(
            f"{path.name}: не нашли секцию stack: на верхнем уровне"
        )
    for i in range(stack_start + 1, len(lines)):
        raw = lines[i]
        if not raw.strip():
            continue
        if _indent(raw) == 0:
            break
        stripped = raw.strip()
        kv = _split_kv(stripped)
        if kv is not None and kv[0] == "commands":
            if kv[1] is not None:
                raise ProfileParseError(
                    f"{path.name}: stack.commands записан вне диалекта "
                    f"мини-ридера ({stripped[:40]}...) — ожидается block-style"
                )
            child_indent = None
            for j in range(i + 1, len(lines)):
                if lines[j].strip() and _indent(lines[j]) > _indent(raw):
                    child_indent = _indent(lines[j])
                    break
                if lines[j].strip() and _indent(lines[j]) <= _indent(raw):
                    break
            if child_indent is None:
                raise ProfileParseError(
                    f"{path.name}: блок stack.commands пуст"
                )
            pairs, _ = _mapping_pairs(lines, i + 1, child_indent)
            return pairs
    raise ProfileParseError(
        f"{path.name}: не нашли stack.commands (schema требует build/test)"
    )


def _manifest_entries(path):
    """files из манифеста: список записей с path/hash (и template).

    None = файл не читается; block-скаляров safe_dump для путей и хешей
    не пишет, поэтому достаточно однострочных пар."""
    lines = _yaml_lines(path)
    if lines is None:
        return None
    for i, raw in enumerate(lines):
        if raw.strip() == "files:" and _indent(raw) == 0:
            break
    else:
        return None
    entries = []
    current = None
    for raw in lines[i + 1:]:
        if not raw.strip():
            continue
        stripped = raw.strip()
        if _indent(raw) == 0 and not stripped.startswith("- "):
            break
        if stripped.startswith("- "):
            current = {}
            entries.append(current)
            stripped = stripped[2:].strip()
            if not stripped:
                continue
        if current is None:
            continue
        kv = _split_kv(stripped)
        if kv is not None and kv[1] is not None:
            current[kv[0]] = _unquote(kv[1])
    return entries


# ── проверки ─────────────────────────────────────────────────────────────────


def _nav_section_links(text):
    """Обязательные ссылки из секций навигации (`## Navigation`, `## Skills`).

    Толерантность к рукописной навигации (T32, augment-репы): prose под
    подсекциями рукописного `## Navigation` — не ссылки, и не должен валить
    проверку. Проверяются ровно два класса кандидатов:

    1. markdown-ссылки `[text](path)` — явная ссылка: не резолвится = FAIL;
    2. backtick-путь первым токеном пункт-строки ``- `path` `` — формат
       генератора «- `path` — назначение»: не резолвится = FAIL.

    Остальные backtick-токены строки — проза (упоминания в тексте, ячейки
    таблиц, шорткаты вида `_index.md`): не проверяются. Пути резолвятся
    файлом ИЛИ каталогом — рукописные карты ссылаются на каталоги групп
    (`docs/wiki/decisions/`). Абсолютные пути и `..` отбрасываются — за
    корень репы не статают. Флаг секции сбрасывается на любом заголовке:
    подсекции `### ` рукописной навигации не продолжают секцию. Вне секций
    пути не проверяются — в остальном файле backtick-токены бывают и не
    путями (команды)."""
    link_sections = ("## Navigation", "## Skills")
    in_nav = False
    found = []
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            in_nav = line.strip() in link_sections
            continue
        if not in_nav:
            continue
        candidates = re.findall(r"\]\(([^)\s]+)\)", line)
        entry = re.match(r"\s*[-*]\s*`([^`]+)`", line)
        if entry:
            candidates.append(entry.group(1))
        for candidate in candidates:
            candidate = candidate.strip()
            if candidate.startswith(("#", "http://", "https://")):
                continue
            if not re.fullmatch(r"[A-Za-z0-9_./-]+", candidate):
                continue
            if _unsafe_rel(candidate):
                continue
            if "/" not in candidate and "." not in candidate:
                continue
            found.append(candidate)
    return found


def check_nav_links():
    sources = [p for p in (AGENTS_MD, NAV_SNIPPET) if p.is_file()]
    for source in sources:
        seen = set()
        for link in _nav_section_links(
            source.read_text(encoding="utf-8", errors="replace")
        ):
            if link in seen:
                continue
            seen.add(link)
            if not ((ROOT / link).is_file() or (ROOT / link).is_dir()):
                fail("links", f"{link}: не существует (ссылка из {source.name})")


def check_commands():
    try:
        commands = _profile_commands(PROFILE)
    except ProfileParseError as exc:
        fail("commands", str(exc))
        return
    for name in sorted(commands):
        command = commands[name]
        try:
            tokens = shlex.split(command)
        except ValueError:
            fail("commands", f"stack.commands.{name}: {command!r} — не парсится как команда")
            continue
        if not tokens:
            continue
        if tokens[0] == "make" and len(tokens) > 1:
            target = tokens[1]
            if MAKEFILE.is_file():
                if target not in _makefile_targets():
                    fail("commands", f"stack.commands.{name}: 'make {target}' — таргет '{target}' не найден в Makefile")
            elif not shutil.which("make"):
                fail("commands", f"stack.commands.{name}: 'make {target}' — Makefile нет и бинарь make не найден в PATH")
        elif not shutil.which(tokens[0]):
            fail("commands", f"stack.commands.{name}: {command!r} — исполняемый файл '{tokens[0]}' не найден в PATH")


def _makefile_targets():
    """Имена явных таргетов: строки `target:` без `.`-префикса (`.PHONY`
    и суффиксные правила не считаются)."""
    targets = set()
    for line in MAKEFILE.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^([^\s#$.][^=:]*?)\s*:(?:[^=]|$)", line)
        if m:
            targets.update(m.group(1).split())
    return targets


def check_manifest_hashes():
    """Хеш-контроль generated-файлов: расхождение = «правлен руками».
    Скрипт только репортит — решение (keep-local / regenerate) за update."""
    entries = _manifest_entries(MANIFEST)
    if entries is None:
        fail("manifest", f"{MANIFEST.name}: манифест не читается — сначала init")
        return
    for entry in entries:
        rel = entry.get("path", "")
        expected = entry.get("hash", "")
        if not rel:
            continue
        if _unsafe_rel(rel):
            fail("manifest", f"{rel}: небезопасный путь в манифесте (absolute или ..)")
            continue
        target = ROOT / rel
        if not target.is_file():
            fail("manifest", f"{rel}: файл из манифеста удалён (перегенерируй update или восстанови)")
            continue
        try:
            digest = "sha256:" + hashlib.sha256(target.read_bytes()).hexdigest()
        except OSError as exc:
            fail("manifest", f"{rel}: файл не читается "
                 f"({exc.strerror or 'причина чтения не сообщена'})")
            continue
        if digest != expected:
            fail("manifest", f"{rel}: правлен руками — sha256 на диске не совпал с манифестом (update предложит keep-local / regenerate)")


# ── evidence: целостность реестра (claims_require_evidence) ──────────────────
# Реестр evidence в профиле — хранилище, не проверка: человек может вписать
# status: CONFIRMED без лога, и генератор это отрендерит. Скрипт обязан
# проверять фактическую целостность реестра (как ссылки навигации и команды):
#   1. log_path указывает на существующий файл (клиент может положить лог
#      в репу или в артефактный каталог; отсутствие файла = FAIL);
#   2. запись со статусом CONFIRMED обязана иметь exit_code и input_version;
#   3. input_version, содержащая отпечаток коммита («@<sha>»), не должна
#      отставать от текущего HEAD — просроченная запись = FAIL.
# НЕ проверяется (честный пропуск, не тишина): формат input_version без
# отпечатка (нечего сверять) и случаи, когда git недоступен / статус не
# CONFIRMED. Поле, которого нет, для CONFIRMED — та же разорванная запись.


def _evidence_claims(path):
    """claims из секции evidence.profile: список dict на утверждение.

    None — секции evidence/claims нет (проверять нечего). Бросает
    ProfileParseError на структуру вне диалекта мини-ридера (flow-style,
    claims не списком) — целостность не проверяется тихо."""
    lines = _yaml_lines(path)
    if lines is None:
        return None
    claims_indent = None
    claims_start = None
    for i, raw in enumerate(lines):
        if raw.strip() == "claims:":
            claims_indent = _indent(raw)
            claims_start = i
            break
    if claims_start is None:
        return None
    claims = []
    current = None
    for raw in lines[claims_start + 1:]:
        if not raw.strip():
            continue
        if _indent(raw) <= claims_indent:
            break
        stripped = raw.strip()
        if stripped.startswith("- "):
            if current is not None:
                claims.append(current)
            current = {}
            stripped = stripped[2:].strip()
            kv = _split_kv(stripped)
            if kv is not None and kv[1] is not None:
                current[kv[0]] = _unquote(kv[1])
            continue
        if current is not None:
            kv = _split_kv(stripped)
            if kv is not None and kv[1] is not None:
                current[kv[0]] = _unquote(kv[1])
    if current is not None:
        claims.append(current)
    return claims or None


def _git_head_short():
    """Короткий SHA текущего HEAD; None, если git недоступен/не репа."""
    try:
        r = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True,
        )
    except OSError:
        return None
    if r.returncode != 0:
        return None
    return r.stdout.strip() or None


def check_evidence():
    """Целостность реестра evidence (см. docstring блока)."""
    if not _profile_flag("claims_require_evidence"):
        return
    claims = _evidence_claims(PROFILE)
    if not claims:
        return
    head = _git_head_short()
    for claim in claims:
        claim_id = claim.get("claim_id") or "?"
        status = claim.get("status") or ""
        log_path = claim.get("log_path") or ""
        exit_code = claim.get("exit_code") or ""
        input_version = claim.get("input_version") or ""
        if log_path:
            if _unsafe_rel(log_path):
                fail("evidence", f"{claim_id}: небезопасный log_path {log_path!r} (absolute или ..)")
            elif not (ROOT / log_path).is_file():
                fail("evidence", f"{claim_id}: log_path {log_path!r} не существует")
        if status == "CONFIRMED":
            if not exit_code:
                fail("evidence", f"{claim_id}: статус CONFIRMED без exit_code")
            if not input_version:
                fail("evidence", f"{claim_id}: статус CONFIRMED без input_version")
        if input_version and "@" in input_version and head is not None:
            embedded = input_version.split("@", 1)[1].split()[0]
            embedded = embedded.strip("/").strip()
            if embedded and not head.startswith(embedded) and not embedded.startswith(head):
                fail("evidence", f"{claim_id}: input_version {input_version!r} устарел (HEAD={head})")


def _profile_flag(name):
    """Булев флаг верхнего уровня в профиле: process.<name>."""
    lines = _yaml_lines(PROFILE)
    if lines is None:
        return False
    in_process = False
    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _indent(raw) == 0:
            in_process = stripped == "process:"
            continue
        if in_process:
            kv = _split_kv(stripped)
            if kv is not None and kv[0] == name:
                return str(kv[1]).strip().lower() in ("true", "yes", "1")
    return False


def _profile_harnesses():
    """harnesses профиля: список имён; None — профиль не читается.

    Вне профиля (ключа нет) — []: сниппетов нет, проверять нечего.
    Top-level `harnesses:` с непустым инлайн-значением (flow-style,
    `harnesses: [claude-code]`) — ProfileParseError: тихий возврат []
    здесь означал бы, что ни одна обязательная возможность из
    harness_enforcement не проверена, а CI зелёный — громкий FAIL
    вместо тихого пропуска проверки, как и у остальных вне-диалектных
    структур."""
    lines = _yaml_lines(PROFILE)
    if lines is None:
        return None
    start = None
    for i, raw in enumerate(lines):
        stripped = raw.strip()
        if _indent(raw) == 0 and stripped.startswith("harnesses:"):
            inline = stripped[len("harnesses:"):].strip()
            if inline:
                raise ProfileParseError(
                    "harnesses: записан вне диалекта мини-ридера "
                    f"({stripped[:40]}) — ожидается block-style "
                    "(элементы `- имя` на уровне секции); обязательные "
                    "возможности harness_enforcement не будут проверены"
                )
            start = i
            break
    if start is None:
        return []
    items = []
    for raw in lines[start + 1:]:
        if not raw.strip():
            continue
        if _indent(raw) == 0 and not raw.strip().startswith("- "):
            break  # следующая секция верхнего уровня
        stripped = raw.strip()
        if not stripped.startswith("- "):
            raise ProfileParseError(
                f"harnesses: элемент вне диалекта мини-ридера: {stripped[:40]}"
            )
        items.append(_unquote(stripped[2:].strip()))
    return items


def _harness_enforcement_map():
    """harness_enforcement профиля: {harness: [обязательные возможности]}.

    Секции нет — {} (обязательных нет, все фрагменты необязательные).
    Запись вне диалекта (flow-style, ключ вне `- `-записи) —
    ProfileParseError: молчаливый пропуск обязательной проверки нельзя."""
    lines = _yaml_lines(PROFILE)
    if lines is None:
        raise ProfileParseError(f"{PROFILE.name}: профиль не читается")
    start = None
    for i, raw in enumerate(lines):
        if raw.strip() == "harness_enforcement:" and _indent(raw) == 0:
            start = i
            break
    if start is None:
        return {}
    entries = []
    current = None
    pending_caps = None
    caps_indent = 0
    for raw in lines[start + 1:]:
        if not raw.strip():
            continue
        stripped = raw.strip()
        indent = _indent(raw)
        if indent == 0 and not stripped.startswith("- "):
            break  # следующая секция верхнего уровня
        if stripped.startswith("- "):
            if pending_caps is not None and indent >= caps_indent:
                pending_caps.append(_unquote(stripped[2:].strip()))
                continue
            current = {}
            entries.append(current)
            pending_caps = None
            kv = _split_kv(stripped[2:].strip())
            if kv is not None and kv[1] is not None:
                current[kv[0]] = _unquote(kv[1])
            continue
        kv = _split_kv(stripped)
        if kv is None:
            continue
        key, value = kv
        if value is not None and value[0] in "[{":
            raise ProfileParseError(
                f"harness_enforcement: {key} записан вне диалекта "
                f"мини-ридера ({stripped[:40]}) — ожидается block-style"
            )
        if current is None:
            raise ProfileParseError(
                f"harness_enforcement: ключ {key!r} вне записи списка "
                "(каждая запись начинается с `- harness: ...`)"
            )
        if value is None:
            # вложенный блок: capabilities: (+ элементы `- x` глубже)
            pending_caps = []
            current[key] = pending_caps
            caps_indent = indent
            continue
        current[key] = _unquote(value)
    mandatory: dict = {}
    for entry in entries:
        harness = entry.get("harness")
        if not harness:
            raise ProfileParseError(
                "harness_enforcement: запись без harness — обязательность "
                "не может быть привязана к харнессу"
            )
        mandatory.setdefault(str(harness), []).extend(
            str(cap) for cap in entry.get("capabilities") or []
        )
    return mandatory


# ── snippets: сверка сниппетов харнессов с конфигами ─────────────────────────
# Сниппет .scaffold/harness/<harness>.md — готовые к вставке фрагменты;
# проверка подтверждает конфигурацию, а не фактическое поведение харнесса.
# Обязательность задаётся harness_enforcement профиля: нет конфига,
# несовпадение или непарсимый конфиг — провал для обязательной возможности
# (с путём сниппета; непарсимый — со словами «не проверено»), печатное
# предупреждение для необязательной. Предупреждения exit code не меняют.
# Сравниваются только управляемые значения из сниппета; посторонние
# настройки конфига не трогаются и не оцениваются. Конфиги пользователя
# (профиль DSH) — только с --local (см. _check_dsh_profile).


def _json_subset(expected, actual):
    """Ожидаемое вложено в фактическое: словари — рекурсивно (каждый ключ
    ожидаемого есть с subset-равным значением), списки — каждый элемент
    ожидаемого равен какому-то элементу фактического, остальное —
    равенством."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False
        return all(
            key in actual and _json_subset(value, actual[key])
            for key, value in expected.items()
        )
    if isinstance(expected, list):
        if not isinstance(actual, list):
            return False
        return all(
            any(_json_subset(item, other) for other in actual)
            for item in expected
        )
    return expected == actual


def _snippet_blocks(text):
    """[(capability, объект)] по фрагментам сниппета: заголовок
    `## <capability>` плюс следующий за ним fenced ```json блок.
    Блок с битым JSON пропускается — сниппет в манифесте, его правка
    ловится проверкой хешей (check_manifest_hashes), здесь это не второй
    канал той же проверки."""
    blocks = []
    capability = None
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("## "):
            capability = line[3:].strip()
        elif line.strip() == "```json":
            end = None
            for j in range(i + 1, len(lines)):
                if lines[j].strip() == "```":
                    end = j
                    break
            if end is not None and capability is not None:
                try:
                    blocks.append(
                        (capability, json.loads("\n".join(lines[i + 1:end])))
                    )
                except ValueError:
                    pass
            i = end if end is not None else i
        i += 1
    return blocks


def _report_snippet_problem(capability, mandatory_caps, message, snippet_rel):
    """Провал для обязательной возможности, предупреждение для остальных."""
    message = f"{snippet_rel}: {capability}: {message}"
    if capability in mandatory_caps:
        fail("snippets", message)
    else:
        print(f"  предупреждение: {message}")


def _check_repo_config(harness, blocks, mandatory_caps, snippet_rel):
    """Репозиторный конфиг CONFIG_PATH[harness], строгий JSON (комментарии
    делают конфиг непарсимым). Сверяются только фрагменты сниппета."""
    config_rel = CONFIG_PATH.get(harness)
    problem = None
    actual = None
    if config_rel is None:
        problem = "нет конфига уровня репы — не проверено"
    elif not (ROOT / config_rel).is_file():
        problem = "нет конфига — не проверено"
    else:
        try:
            actual = json.loads(
                (ROOT / config_rel).read_text(encoding="utf-8", errors="replace")
            )
        except ValueError:
            problem = "конфиг не парсится как строгий JSON — не проверено"
    for capability, expected in blocks:
        if problem is not None:
            message = problem
        else:
            # Фрагмент реально сверен со значениями конфига (совпал или
            # нет — сравнение было): OK-строка вправе это заявлять.
            global snippets_compared
            snippets_compared += 1
            if _json_subset(expected, actual):
                continue  # управляемые значения на месте — молча
            message = "значение из сниппета не совпало с конфигом"
        _report_snippet_problem(capability, mandatory_caps, message, snippet_rel)


def _check_dsh_profile(blocks, mandatory_caps, local, snippet_rel):
    """Конфиг DSH — профиль пользователя
    ~/.dsh/profiles/<профиль>/cordis.patch.yml, не файл репы: репозиторный
    CI его не читает (одна строка про «локально»). С --local каждый
    присутствующий профиль читается мини-ридером; не читается — «не
    проверено»; профиля нет — предупреждение."""
    if not local:
        print(
            f"  {snippet_rel}: конфиг DSH — профиль пользователя "
            "(~/.dsh/profiles/<профиль>/cordis.patch.yml), не файл репы; "
            f"проверяется локально: python3 -I {Path(__file__).name} --local"
        )
        return
    base = Path.home() / ".dsh" / "profiles"
    profiles = sorted(base.glob("*/cordis.patch.yml")) if base.is_dir() else []
    if not profiles:
        print(
            "  предупреждение: профиль DSH не найден "
            "(~/.dsh/profiles/*/cordis.patch.yml) — не проверено"
        )
        return
    for profile_path in profiles:
        lines = _yaml_lines(profile_path)
        problem = None
        if lines is None:
            problem = "не проверено: профиль не читается"
        else:
            try:
                _mapping_pairs(lines, 0, 0)
            except ProfileParseError as exc:
                problem = f"не проверено: профиль вне диалекта мини-ридера ({exc})"
        for capability, _expected in blocks:
            if problem is not None:
                _report_snippet_problem(
                    capability, mandatory_caps,
                    f"{profile_path}: {problem}", snippet_rel,
                )
                continue
            # Профиль прочитан, но значения фрагментов автоматически не
            # сверяются: обязательная возможность не может остаться без
            # результата (дизайн 8: «невозможность проверить» — не зелёный
            # цвет) — провал с «не проверено»; необязательная —
            # предупреждение.
            message = (
                f"{snippet_rel}: {capability}: {profile_path} прочитан, "
                "значения фрагментов автоматически не сверяются — "
                "не проверено; сверь вставку вручную"
            )
            if capability in mandatory_caps:
                fail("snippets", message)
            else:
                print(f"  предупреждение: {message}")


def check_snippets(local=False):
    """Проверка 5: сниппеты харнессов vs конфиги (см. docstring блока)."""
    try:
        harnesses = _profile_harnesses()
        mandatory = _harness_enforcement_map()
    except ProfileParseError as exc:
        fail("snippets", str(exc))
        return
    if harnesses is None:
        return
    for harness in harnesses:
        snippet_rel = SNIPPET_DIR + "/" + str(harness) + ".md"
        snippet_path = ROOT / snippet_rel
        declared = [
            cap for cap in SNIPPET_CAPABILITIES.get(str(harness), [])
            if cap in mandatory.get(str(harness), [])
        ]
        if not snippet_path.is_file():
            # Сниппета нет — по харнессу проверять нечего; молча, ЕСЛИ ТО
            # не объявлена обязательная сниппетная возможность: её
            # проверить нечем — это провал.
            for capability in declared:
                fail(
                    "snippets",
                    f"{snippet_rel}: сниппета нет — обязательная "
                    f"возможность '{capability}' не проверена",
                )
            continue
        try:
            blocks = _snippet_blocks(
                snippet_path.read_text(encoding="utf-8", errors="replace")
            )
        except OSError as exc:
            fail("snippets", f"{snippet_rel}: сниппет не читается "
                 f"({exc.strerror or 'причина чтения не сообщена'})")
            continue
        present = {capability for capability, _expected in blocks}
        for capability in declared:
            if capability not in present:
                fail(
                    "snippets",
                    f"{snippet_rel}: обязательная возможность "
                    f"'{capability}' отсутствует в сниппете — не проверено",
                )
        if str(harness) == "dsh":
            _check_dsh_profile(
                blocks, mandatory.get(str(harness), []), local, snippet_rel
            )
        else:
            _check_repo_config(
                str(harness), blocks,
                mandatory.get(str(harness), []), snippet_rel,
            )


# ── вывод ────────────────────────────────────────────────────────────────────


def main():
    local = "--local" in sys.argv
    check_nav_links()
    check_commands()
    check_manifest_hashes()
    check_evidence()
    check_snippets(local)
    if failures:
        print("check-scaffold: FAIL — есть проваленные проверки")
        seen = None
        for check, message in failures:
            if check != seen:
                print(f"\n[FAIL] {CHECK_TITLES.get(check, check)}:")
                seen = check
            print(f"  - {message}")
        return 1
    ok = (
        "check-scaffold: OK — ссылки навигации живы, команды профиля "
        "резолвятся, файлы манифеста не правлены, реестр evidence цел"
    )
    if snippets_compared:
        ok += ", сниппеты харнессов сверены"
    print(ok)
    return 0


if __name__ == "__main__":
    sys.exit(main())
