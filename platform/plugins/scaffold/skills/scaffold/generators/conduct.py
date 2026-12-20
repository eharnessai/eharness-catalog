"""Conduct data model: constants, the mechanism table and the IR builder.

``conduct`` — опт-ин таргет «регламент агента с машинным
принуждением». Этот модуль — единственная модель его машинного
источника правил: константы (состояния карточек, переходы, ядро
запретов), таблица ``RULE_MECHANISM`` (какое правило каким механизмом
исполняется на каком харнесе) и :func:`build_ir` — чистый построитель
IR ``.scaffold/conduct.runtime.json`` (спека §6.3). Никакого рендера и
шаблонов здесь нет: рендер — задача ``render``/``harness``, этот модуль
им подчинён и никогда их не импортирует.

Standard library only (plus ``generators.paths``) — ``profile_loader``
and ``harness`` import this module, which must stay importable without
the jinja2 render chain. ``build_ir`` is pure: no I/O, no clock, no
randomness — детерминированный рендер и sha256-манифест на этом стоят.
"""

from __future__ import annotations

# Re-exported for Tasks 2/3/5 (render, adapters, check script): the IR
# path lives in paths.py like every other control-file name.
from generators.paths import CONDUCT_IR_NAME

# --- opt-in target and its artifacts ------------------------------------

CONDUCT_TARGET = "conduct"
CONDUCT_MD_PATH = "ai/conduct.md"
CONDUCT_IR_TEMPLATE = "conduct-runtime.j2"
CONDUCT_SCHEMA = "scaffold-conduct/1"

# --- cards (ai/orchestration.md dictionary; no new words) ---------------

CARD_DIR = "docs/tasks"
CARD_TEMPLATE = "docs/tasks/task-card.template.md"
# Сервисная зона: карточки и отчёты пишутся без активной карточки.
SERVICE_GLOBS = ("docs/tasks/**",)

CARD_STATES = (
    "PLANNED", "RUNNING", "SUBMITTED", "ACCEPTED", "CHANGES_REQUESTED",
)
ACTIVE_STATES = ("RUNNING", "SUBMITTED")
OWNER_ONLY_STATES = ("RUNNING", "ACCEPTED")
# Заморозка write_scope (правило card.scope_frozen): в этих состояниях
# карточки агент не меняет строку write_scope — смена области идёт через
# CHANGES_REQUESTED и новое RUNNING владельца (спека §6.2, §11).
FROZEN_SCOPE_STATES = ("RUNNING", "SUBMITTED", "ACCEPTED")

OWNER = "owner"
IMPLEMENTER = "implementer"
# Спека §6.1 — порядок существенен (попадает в IR как есть).
TRANSITIONS: tuple[dict[str, str], ...] = (
    {"from": "PLANNED", "to": "RUNNING", "by": OWNER},
    {"from": "RUNNING", "to": "SUBMITTED", "by": IMPLEMENTER},
    {"from": "SUBMITTED", "to": "ACCEPTED", "by": OWNER},
    {"from": "SUBMITTED", "to": "CHANGES_REQUESTED", "by": OWNER},
    {"from": "CHANGES_REQUESTED", "to": "RUNNING", "by": OWNER},
)
# Сторона агента таблицы переходов (спека §6.1, §6.3, решение 13): агент
# создаёт карточку в начальном состоянии и делает только переходы
# исполнителя; каждый другой переход — владельца. Оба значения выводятся
# из словаря выше, новых слов нет; хук проводит их (§8, шаг 4).
INITIAL_STATE = CARD_STATES[0]
AGENT_TRANSITIONS: tuple[tuple[str, str], ...] = tuple(
    (t["from"], t["to"]) for t in TRANSITIONS if t["by"] == IMPLEMENTER
)

# --- rules (closed vocabularies; spec §6.2, plan Global Constraints) ----

# Zone form fed to the existing ``_deny_glob`` output convention (no
# ``/**``); the IR carries the path form below.
CORE_DENY_ZONES = (".git", ".scaffold")
CORE_DENY_PATHS = (".git/**", ".scaffold/**")

RULE_SOURCES = ("core", "profile-override", "harness-default")
RULE_EFFECTS = ("deny", "ask")
RULE_TOOLS = ("file-write", "bash")
MECHANISMS = ("hook", "permission-rule", "ci-postfactum", "prose")

ACTION_COMMANDS = {
    "commit": "git commit",
    "push": "git push",
    "merge": "git merge",
}

# --- mechanism table (spec §7.3) -----------------------------------------

# ``harness-default`` — зарезервированный источник: правил с ним эта
# версия не генерирует, значение живёт в словаре ради аудита (решение 10).
RULE_MECHANISM: dict[tuple[str, str], str] = {
    ("write.needs_running_card@core", "claude-code"): "hook",
    ("write.needs_running_card@core", "opencode"): "prose",
    ("write.needs_running_card@core", "kilo"): "prose",
    ("write.needs_running_card@core", "dsh"): "prose",
    ("write.deny_zone@core", "claude-code"): "permission-rule",
    ("write.deny_zone@core", "opencode"): "permission-rule",
    ("write.deny_zone@core", "kilo"): "permission-rule",
    ("write.deny_zone@core", "dsh"): "prose",
    ("write.deny_zone@profile-override", "claude-code"): "permission-rule",
    ("write.deny_zone@profile-override", "opencode"): "permission-rule",
    ("write.deny_zone@profile-override", "kilo"): "permission-rule",
    ("write.deny_zone@profile-override", "dsh"): "prose",
    ("card.owner_only_state@core", "claude-code"): "hook",
    ("card.owner_only_state@core", "opencode"): "prose",
    ("card.owner_only_state@core", "kilo"): "prose",
    ("card.owner_only_state@core", "dsh"): "prose",
    ("card.scope_frozen@core", "claude-code"): "hook",
    ("card.scope_frozen@core", "opencode"): "prose",
    ("card.scope_frozen@core", "kilo"): "prose",
    ("card.scope_frozen@core", "dsh"): "prose",
    ("action.ask@profile-override", "claude-code"): "permission-rule",
    ("action.ask@profile-override", "opencode"): "prose",
    ("action.ask@profile-override", "kilo"): "prose",
    ("action.ask@profile-override", "dsh"): "prose",
}

# claude-code hook, spec §6.3 (forms from the fact check, not memory).
HOOK_EVENT = "PreToolUse"
HOOK_MATCHER = "Edit|Write"
HOOK_COMMAND = (
    'python3 -I "$CLAUDE_PROJECT_DIR/.scaffold/check-scaffold.py" --admit'
)

_CONDUCT_REF = "регламент — ai/conduct.md"

# detail/remediation_hint текстов — прерогатива исполнителя (спека §16):
# одно предложение, с отсылкой к карточке и ai/conduct.md.
_NEEDS_RUNNING_CARD_DETAIL = (
    "Запись файла требует активной карточки задачи в состоянии RUNNING,"
    " чей write_scope покрывает путь."
)
_NEEDS_RUNNING_CARD_HINT = (
    "Открой карточку в docs/tasks, попроси владельца перевести её в"
    f" RUNNING и веди файл в её write_scope; {_CONDUCT_REF}."
)
_DENY_ZONE_CORE_DETAIL = (
    "Служебные зоны репы (.git, .scaffold) запрещены к записи всегда —"
    " там служебное состояние репы и скилла."
)
_DENY_ZONE_CORE_HINT = (
    "В служебные зоны агент не пишет; исключение согласуй с владельцем"
    f" отдельно, {_CONDUCT_REF}."
)
_DENY_ZONE_PROFILE_DETAIL = (
    "Зоны профиля с machine_deny запрещены к записи машинно, а не только"
    " текстом."
)
_DENY_ZONE_PROFILE_HINT = (
    "В запретные зоны профиля не пишешь; нужен доступ — согласуй с"
    f" владельцем зоны, {_CONDUCT_REF}."
)
_OWNER_ONLY_STATE_DETAIL = (
    "Статусы RUNNING и ACCEPTED в карточке ставит владелец руками —"
    " инструментом записи агенту их вводить нельзя."
)
_OWNER_ONLY_STATE_HINT = (
    "Не переводишь карточку в RUNNING или ACCEPTED сам — жди владельца,"
    f" {_CONDUCT_REF}."
)
_SCOPE_FROZEN_DETAIL = (
    "Строку write_scope карточки в RUNNING, SUBMITTED или ACCEPTED агент не"
    " меняет — смена области идёт через CHANGES_REQUESTED и новое RUNNING"
    " владельца."
)
_SCOPE_FROZEN_HINT = (
    "Не расширяешь write_scope сам — попроси владельца перевести карточку в"
    f" CHANGES_REQUESTED и обратно в RUNNING, {_CONDUCT_REF}."
)


class ConductError(ValueError):
    """Bad conduct profile data (e.g. an unknown ``conduct.ask`` action).
    The caller surfaces it like ``ProfileError`` — at the profile gate,
    never as a silent wrong rule."""


def conduct_active(profile: dict) -> bool:
    """True when the profile opts in to the conduct target."""
    return CONDUCT_TARGET in (profile.get("targets") or [])


def ask_commands(ask: list[str]) -> list[str]:
    """Claude Code permission entries per ask action, in ``ask`` order:
    the exact command and its any-args pair (fact check: two entries).
    An unknown action raises :class:`ConductError` naming ``$.conduct.ask``
    — the same contract as :func:`build_ir`, never a bare ``KeyError``
    (Task 1 review carry-over: both entry points fail at the profile gate
    with the same message style)."""
    commands: list[str] = []
    for action in ask:
        if action not in ACTION_COMMANDS:
            raise ConductError(
                f"$.conduct.ask: неизвестное действие {action!r} — "
                f"разрешены {', '.join(ACTION_COMMANDS)}"
            )
        command = ACTION_COMMANDS[action]
        commands.append(f"Bash({command})")
        commands.append(f"Bash({command} *)")
    return commands


def _status_control_entry(harness: str) -> dict:
    """One status_control block (spec §6.3): who moves which state and by
    which mechanism — hook only where a hook exists (claude-code)."""
    return {
        "owner": [
            f"{t['from']}->{t['to']}" for t in TRANSITIONS if t["by"] == OWNER
        ],
        "implementer": [
            f"{t['from']}->{t['to']}" for t in TRANSITIONS if t["by"] == IMPLEMENTER
        ],
        "mechanism": "hook" if harness == "claude-code" else "prose",
    }


def _deny_zone_rule(source: str, paths: list[str], detail: str, hint: str) -> dict:
    return {
        "id": "write.deny_zone",
        "source": source,
        "effect": "deny",
        "tool": "file-write",
        "paths": paths,
        "detail": detail,
        "remediation_hint": hint,
    }


def _ask_action_rule(action: str) -> dict:
    command = ACTION_COMMANDS[action]
    return {
        "id": "action.ask",
        "source": "profile-override",
        "effect": "ask",
        "tool": "bash",
        "actions": [action],
        "detail": (
            f"Команда «{command}» выполняется только с явного согласия"
            " владельца."
        ),
        "remediation_hint": (
            "Запроси согласие владельца и выполняй команду только после"
            f" явного «да», {_CONDUCT_REF}."
        ),
    }


def build_ir(
    profile: dict, deny_zones: list[str] = (), *, version: str
) -> dict:
    """The conduct IR of spec §6.3, keys in the shown order; pure.

    ``deny_zones`` are already-normalized profile zone paths (the caller
    runs ``harness._deny_glob``); each is emitted as ``"<zone>/**"`` under
    the single ``write.deny_zone@profile-override`` rule — no zones, no
    rule. ``conduct.ask`` actions outside :data:`ACTION_COMMANDS` raise
    :class:`ConductError` naming ``$.conduct.ask``; an unknown harness in
    ``profile["harnesses"]`` raises the same error naming ``$.harnesses``
    (never a bare ``KeyError`` from the mechanism table). ``version`` is
    the template version stamped into the ``generated`` marker
    (keyword-only: the caller owns the version, this module never guesses
    it).
    """
    ask = list((profile.get("conduct") or {}).get("ask") or [])
    unknown = [action for action in ask if action not in ACTION_COMMANDS]
    if unknown:
        raise ConductError(
            f"$.conduct.ask: неизвестное действие {unknown[0]!r} — "
            f"разрешены {', '.join(ACTION_COMMANDS)}"
        )

    harness_names = list(profile.get("harnesses") or [])
    known_harnesses = {harness for _key, harness in RULE_MECHANISM}
    unknown_harnesses = [
        harness for harness in harness_names if harness not in known_harnesses
    ]
    if unknown_harnesses:
        raise ConductError(
            f"$.harnesses: неизвестный харнес {unknown_harnesses[0]!r} — "
            f"разрешены {', '.join(sorted(known_harnesses))}"
        )

    rules: list[dict] = [
        {
            "id": "write.needs_running_card",
            "source": "core",
            "effect": "deny",
            "tool": "file-write",
            "detail": _NEEDS_RUNNING_CARD_DETAIL,
            "remediation_hint": _NEEDS_RUNNING_CARD_HINT,
        },
        _deny_zone_rule(
            "core",
            list(CORE_DENY_PATHS),
            _DENY_ZONE_CORE_DETAIL,
            _DENY_ZONE_CORE_HINT,
        ),
    ]
    if deny_zones:
        rules.append(
            _deny_zone_rule(
                "profile-override",
                [f"{zone}/**" for zone in deny_zones],
                _DENY_ZONE_PROFILE_DETAIL,
                _DENY_ZONE_PROFILE_HINT,
            )
        )
    rules.append(
        {
            "id": "card.owner_only_state",
            "source": "core",
            "effect": "deny",
            "tool": "file-write",
            "detail": _OWNER_ONLY_STATE_DETAIL,
            "remediation_hint": _OWNER_ONLY_STATE_HINT,
        }
    )
    rules.append(
        {
            "id": "card.scope_frozen",
            "source": "core",
            "effect": "deny",
            "tool": "file-write",
            "states": list(FROZEN_SCOPE_STATES),
            "detail": _SCOPE_FROZEN_DETAIL,
            "remediation_hint": _SCOPE_FROZEN_HINT,
        }
    )
    for action in ask:
        rules.append(_ask_action_rule(action))

    harness_names = list(profile.get("harnesses") or [])
    rule_keys = [f"{rule['id']}@{rule['source']}" for rule in rules]

    ir: dict = {
        "generated": (
            f"scaffold: generated v{version} from {CONDUCT_IR_TEMPLATE}; "
            "ручные правки обнаруживаются на update"
        ),
        "schema": CONDUCT_SCHEMA,
        "repo": (profile.get("meta") or {}).get("name", ""),
        "card": {
            "dir": CARD_DIR,
            "template": CARD_TEMPLATE,
            "service_globs": list(SERVICE_GLOBS),
            "states": list(CARD_STATES),
            "active_states": list(ACTIVE_STATES),
            "owner_only_states": list(OWNER_ONLY_STATES),
            "initial_state": INITIAL_STATE,
            "agent_transitions": [list(pair) for pair in AGENT_TRANSITIONS],
        },
        "transitions": [dict(transition) for transition in TRANSITIONS],
        "status_control": {
            harness: _status_control_entry(harness) for harness in harness_names
        },
        "rules": rules,
        "harnesses": {
            harness: {
                key: RULE_MECHANISM[(key, harness)] for key in rule_keys
            }
            for harness in harness_names
        },
    }
    if "claude-code" in harness_names:
        ir["hook"] = {
            "event": HOOK_EVENT,
            "matcher": HOOK_MATCHER,
            "command": HOOK_COMMAND,
        }
    return ir


__all__ = [
    "CONDUCT_IR_NAME",
    "CONDUCT_TARGET",
    "CONDUCT_MD_PATH",
    "CONDUCT_IR_TEMPLATE",
    "CONDUCT_SCHEMA",
    "CARD_DIR",
    "CARD_TEMPLATE",
    "SERVICE_GLOBS",
    "CORE_DENY_PATHS",
    "CORE_DENY_ZONES",
    "CARD_STATES",
    "ACTIVE_STATES",
    "OWNER_ONLY_STATES",
    "FROZEN_SCOPE_STATES",
    "INITIAL_STATE",
    "AGENT_TRANSITIONS",
    "TRANSITIONS",
    "RULE_SOURCES",
    "RULE_EFFECTS",
    "RULE_TOOLS",
    "MECHANISMS",
    "ACTION_COMMANDS",
    "RULE_MECHANISM",
    "ConductError",
    "conduct_active",
    "ask_commands",
    "build_ir",
]
