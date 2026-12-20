"""Capability tables for the supported agent runtimes (Task 9).

Single source of what each harness can enforce and how:
``HARNESS_CAPABILITIES[harness][capability]`` describes one cell with the
four keys ``delivery`` (how the restriction is delivered: ``file`` =
generated agent file, ``snippet`` = generated snippet in a config/docs
file, ``prose`` = documentation the human applies, ``unsupported`` =
cannot be delivered there), ``mechanism`` (the enforcing primitive),
``activation`` (when it applies) and ``verification`` (how it is checked;
``docs-only`` everywhere until task 14 smoke-tests the verified cells).

Standard library only — ``profile_loader`` imports this module and must
stay importable without the jinja2 render chain. The render side lives
here too (:func:`render_harness`, :func:`render_snippets`) but receives
the jinja2 environment as an argument and only uses jinja2 types under
``from __future__ import annotations`` — no module-level jinja2 import.
``render`` imports from this module; this module must never import
``render``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from generators.conduct import (
    CORE_DENY_ZONES,
    RULE_MECHANISM,
    ask_commands,
    conduct_active,
)
from generators.paths import CHECK_SCRIPT_NAME

if TYPE_CHECKING:  # never imported at runtime: no render-chain dependency
    from jinja2 import Environment

HARNESSES: tuple[str, ...] = ("claude-code", "opencode", "kilo", "dsh")

CAPABILITIES: tuple[str, ...] = (
    "agents", "read_only", "path_deny", "lead_no_write", "stop_hook",
    # conduct (Task 3, spec 7.1): the four new cells sit after stop_hook,
    # before background. They are NOT added to the schema's
    # harness_enforcement.capabilities enum (design decision 6): with
    # conduct on, the CI checks are always mandatory, no extra switch.
    "stage_gates", "kernel_verdict", "subagent_scope", "delivery_receipt",
    "background",
)

# Directories where scaffold-generated agents live in the client repo.
# Harnesses without an entry have no agent directory (dsh).
AGENT_DIR: dict[str, str] = {
    "claude-code": ".claude/agents",
    "opencode": ".opencode/agents",
    "kilo": ".kilo/agents",
}

AGENT_PREFIX = "scaffold-"

# The lead pseudo-role (Task 10): not part of the closed ``roles`` enum —
# it exists only in ``lead-only`` mode, one file per harness.
LEAD_ROLE = "lead"

# Closed role set per the schema enum; the default when the profile names
# no ``orchestration.roles`` (a client that lists harnesses gets the full
# subordinate set, never an empty silent render).
DEFAULT_ROLES: tuple[str, ...] = ("docs-reader", "implementer", "reviewer")

# Shared agent template and its per-role body includes (Task 10). The
# template names travel in the manifest and in the generated marker line,
# so they are constants, not literals at call sites.
AGENT_TEMPLATE = "harness/agent.j2"
LEAD_BODY_TEMPLATE = "harness/lead.j2"
ROLE_BODY_TEMPLATE = "harness/role-{role}.j2"

_HARNESS_BY_DIR: dict[str, str] = {v: k for k, v in AGENT_DIR.items()}

SNIPPET_DIR = ".scaffold/harness"

SNIPPET_PATH: dict[str, str] = {h: f"{SNIPPET_DIR}/{h}.md" for h in HARNESSES}

CONFIG_PATH: dict[str, str] = {
    "claude-code": ".claude/settings.json",
    "opencode": "opencode.json",
    "kilo": ".kilo/kilo.jsonc",
}

# Per-runtime snippets (Task 11): ready-to-paste config fragments rendered
# into ``.scaffold/harness/<harness>.md``. The generator never writes the
# runtime's own config file — the human pastes the fragments. The template
# name travels in the manifest and in the generated marker line, so it is
# a constant, not a literal at call sites.
SNIPPET_TEMPLATE = "harness/snippet.j2"

# DSH has no repo-level configuration (design 8.2): its fragment targets the
# user-level profile, not a repo file. ``<профиль>`` is the user's own DSH
# profile name — the repo cannot know it, so the snippet names the
# placeholder explicitly. The stop-hook snippet involves TWO files: the
# hooks file itself (JSON in the Claude Code format) and the ``- insert:``
# profile patch row that mounts it via ``configPath``.
DSH_CONFIG_HINT = "~/.dsh/profiles/<профиль>/cordis.patch.yml"

# Hooks plugin DSH mounts via the ``- insert:`` row in the user profile
# patch (design 8.2, tag ``dsh-v0.2.0-rc.1``; the shape is unverified
# against the current tag — the snippet says so). The row is
# ``{name: <plugin id>, config: {configPath: <hooks file>}}``.
DSH_HOOKS_PLUGIN = "@deepseek-ai/dsh-hooks-claude-code"

# Example hooks-file name the snippet's ``configPath`` carries: the real
# path is the user's own choice (a relative path resolves against the DSH
# launch cwd), the repo cannot know it.
DSH_HOOKS_FILE_HINT = "hooks.json"


class HarnessError(ValueError):
    """Bad harness data (e.g. an unsafe forbidden-zone path). ``render_all``
    converts this to ``RenderError`` so the render pipeline fails with one
    error type (module header: no import of ``render`` here)."""


def _deny_glob(path: str) -> str:
    """Normalized forbidden-zone path for deny fragments: strips a leading
    ``./`` and trailing slashes (``"./vendor/"`` -> ``"vendor"``). An empty
    path, an absolute path or a path with a ``..`` segment would produce a
    deny rule that does not match what the profile means (or matches
    everything / nothing) — :class:`HarnessError` naming the path, never a
    silent wrong glob."""
    text = str(path)
    if text.startswith("./"):
        text = text[2:]
    text = text.rstrip("/")
    if not text or text == "." or text.startswith("/") or ".." in text.split("/"):
        raise HarnessError(
            f"forbidden_zones: небезопасный путь зоны {str(path)!r} — "
            "путь зоны должен быть относительным путём внутрь репы без "
            "..-сегментов и не точкой (пустой, точка, абсолютный или ../ "
            "путь даёт deny-правило не про то, что имел в виду профиль — "
            "точка даёт глоб Edit(././**), матчащий всю репу)"
        )
    return text


def _stop_hook_command(build: str, test: str, arch: str) -> str:
    """Stop-hook command: build and test must both pass (output to stderr,
    away from the hook's stdout contract), arch appended when the profile
    names one; exit 2 makes the runtime force another step."""
    command = f"{build} 1>&2 && {test} 1>&2"
    if arch:
        command += f" && {arch} 1>&2"
    return command + " || exit 2"


def _snippet_fragment(
    cap: str,
    harness: str,
    *,
    deny_zones: list[str],
    mode: str,
    build: str,
    test: str,
    arch: str,
    conduct_on: bool = False,
    ask_actions: list[str] | None = None,
    hook: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Fragment data for one (harness, capability) cell, or ``None`` when
    the data for it is absent. Content per the task table; every structure
    here is JSON rendered by the template's ``tojson`` filter — no string
    concatenation of JSON.

    ``conduct_on`` (the render-level flag: the conduct target opted in
    AND really rendering — context key ``conduct_rendered``; named
    ``conduct_on``, not ``conduct_active``, so it cannot shadow the
    imported :func:`generators.conduct.conduct_active`), ``ask_actions``
    and ``hook`` come from the conduct IR built in ``render`` (spec 7.2:
    the stage_gates hooks content IS the IR hook — recomputing it here
    would give two sources one edit apart)."""
    if cap == "path_deny":
        zones = list(deny_zones)
        if conduct_on:
            # conduct (spec 7.2): the core zones come first, then the
            # profile's machine_deny zones in profile order, no duplicates
            # (a profile zone equal to a core zone appears once). With
            # conduct the fragment renders even with no profile zones.
            merged: list[str] = []
            for zone in [*CORE_DENY_ZONES, *zones]:
                if zone not in merged:
                    merged.append(zone)
            zones = merged
        if not zones:
            return None
        if harness == "claude-code":
            # Fact check 3 (permissions.md): Edit(path) rules apply to ALL
            # built-in file-editing tools and a Write(path) rule matches
            # nothing — Edit-only for every profile, conduct on or off.
            deny: list[str] = [f"Edit(./{zone}/**)" for zone in zones]
            return {"permissions": {"deny": deny}}
        if harness == "opencode":
            # Same singular ``permission`` map as the agent file (probe-4a).
            # The per-path form inside opencode.json itself was not probed
            # (probe-4a candidate e) — the cell stays docs-only.
            return {"permission": {"edit": {f"{zone}/*": "deny" for zone in zones}}}
        if harness == "kilo":
            return {"permission": {"edit": {f"{zone}/*": "deny" for zone in zones}}}
        return None
    if cap == "stage_gates":
        # conduct (spec 7.2): claude-code only, only with the target really
        # rendering, and only when the IR carries the hook (it does exactly
        # when claude-code is an enabled harness). opencode and kilo get no
        # ask rules — the form is unverified on the owner's build (their
        # stage_gates cell is prose anyway, so the capability table gates
        # them out before the data gate here).
        if not (conduct_on and harness == "claude-code" and hook):
            return None
        data: dict[str, Any] = {}
        if ask_actions:
            data["permissions"] = {"ask": ask_commands(ask_actions)}
        data["hooks"] = {
            hook["event"]: [
                {
                    "matcher": hook["matcher"],
                    "hooks": [{"type": "command", "command": hook["command"]}],
                }
            ]
        }
        return data
    if cap == "lead_no_write":
        # opencode only: the lead pseudo-agent is selected through its own
        # config (the agent file itself comes from Task 10's file delivery);
        # the snippet names the default so a fresh install starts lead-only.
        return (
            {"default_agent": "scaffold-lead"}
            if harness == "opencode" and mode == "lead-only"
            else None
        )
    if cap == "stop_hook":
        if not (build and test):
            return None
        command = _stop_hook_command(build, test, arch)
        if harness == "dsh":
            # Design 8.2 (tag dsh-v0.2.0-rc.1, unverified — the snippet says
            # so): hooks mount through a ``- insert:`` row for
            # ``@deepseek-ai/dsh-hooks-claude-code`` in the user profile
            # patch; the row's ``configPath`` points at a SEPARATE hooks
            # file whose JSON uses the Claude Code format. One fragment, two
            # files; exit 2 in Stop forces one more step.
            return {
                "hooks_file": {
                    "hooks": {"Stop": [{"hooks": [{"type": "command", "command": command}]}]}
                },
                "profile_patch": {
                    "insert": {
                        "name": DSH_HOOKS_PLUGIN,
                        "config": {"configPath": DSH_HOOKS_FILE_HINT},
                    }
                },
            }
        if harness == "claude-code":
            # Claude Code hooks format: the settings.json ``hooks`` map,
            # Stop -> list of matcher entries with the command hooks.
            return {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": command}]}]}}
        return None
    return None


def _cell(
    delivery: str,
    mechanism: str,
    activation: str,
    verification: str = "docs-only",
) -> dict[str, str]:
    """One literal table cell: ``verification`` stays ``docs-only`` unless
    task 14 actually ran the runtime check for the cell (only cells with a
    passed, non-interactive runtime check carry ``smoke-tested``)."""
    return {"delivery": delivery, "mechanism": mechanism,
            "activation": activation, "verification": verification}


# The capability table (delivery / mechanism / activation per cell).
HARNESS_CAPABILITIES: dict[str, dict[str, dict[str, str]]] = {
    "claude-code": {
        "agents":        _cell("file", "none", "automatic"),
        "read_only":     _cell("file", "tool-allowlist", "automatic"),
        "path_deny":     _cell("snippet", "permission-rule", "not-applied"),
        "lead_no_write": _cell("file", "tool-allowlist", "manual-selection"),
        "stop_hook":     _cell("snippet", "hook", "not-applied"),
        # conduct (spec 7.1): the stage_gates fragment (permissions.ask +
        # the PreToolUse hook) is pasted by the human into settings.json —
        # delivery snippet, activation not-applied like path_deny/stop_hook.
        "stage_gates":    _cell("snippet", "hook", "not-applied"),
        # The same hook IS the kernel verdict: --admit rejects an out-of-
        # scope write and an owner-only state write before the tool call
        # (docs-only — the hook form is verified against the docs, not run).
        "kernel_verdict": _cell("snippet", "hook", "not-applied"),
        # Hooks fire inside subagents too (fact check 5), so the write
        # rules reach subagent tool calls through the same stage_gates
        # snippet — no separate enforcement primitive.
        "subagent_scope": _cell("snippet", "hook", "not-applied"),
        # The delivered write set is checked post-factum by the CI audit
        # (check_conduct in .scaffold/check-scaffold.py) — no runtime
        # config enforces it, hence file delivery, ci-postfactum mechanism.
        "delivery_receipt": _cell("file", "ci-postfactum", "not-applied"),
        "background":    _cell("prose", "none", "automatic"),
    },
    "opencode": {
        # Task 14: `opencode agent list` in a scratch repo listed the four
        # generated scaffold-* agents (fork 1.18.29-crpt.53) — the only
        # runtime-verified cell. Same-day manual protocol
        # (docs/evals/orchestration-scenarios.md, Журнал прогона): only the
        # lead (mode: primary) is selectable via `opencode run --agent`;
        # subagent-mode roles are SILENTLY REPLACED by the fork's default
        # primary agent (`build`) — the role path works only via the lead's
        # `task` dispatch, and 8/14 runs hung at fork boot before any
        # session existed.
        "agents":        _cell("file", "none", "automatic", "smoke-tested"),
        # Evidence comment (same protocol, run 1): the agent-file
        # `permissions:` list (action/resource/effect) was NOT applied by
        # this fork — scaffold-lead's read/bash/edit all completed with no
        # denial, and the merged `opencode agent list` permission set shows
        # no edit/shell rules for the scaffold agents. In the Phase 2 pilot
        # (docs/evals/orchestration-cost.md) scaffold-lead starts with that
        # form died three times with exit 12 while solo/build started; the
        # cause was not isolated (the same exit code has an environment
        # cause too, see the changelog). The generator
        # no longer emits it: probe-4a showed the fork's permission
        # vocabulary is the tool names (edit, write, bash, task; there is no
        # shell, resource or effect), read only from the singular
        # `permission:` map that the agent template now renders.
        "read_only":     _cell("file", "permission-rule", "automatic", "smoke-tested"),
        "path_deny":     _cell("snippet", "permission-rule", "not-applied"),
        # Evidence comment: probe-4a (same report) — with the singular map
        # `opencode debug agent` resolved edit/write/bash/task to false and
        # a dispatched role's bash/apply_patch calls came back as
        # "Model tried to call unavailable tool"; the Phase 2 pilot ran
        # scaffold-lead on that form (0 own edits, 0 own commands, 3
        # dispatches). Enforcement is tool removal, not an approval gate.
        "lead_no_write": _cell("file", "permission-rule", "manual-selection", "smoke-tested"),
        "stop_hook":     _cell("unsupported", "none", "not-applied"),
        # conduct (spec 7.1): no hook, and the ask-rule form is unverified
        # on the owner's build — stage gates are prose only here.
        "stage_gates":    _cell("prose", "none", "not-applied"),
        # No runtime hook: the kernel verdict (out-of-scope write, empty
        # write_scope, self-written incident) is caught post-factum by the
        # CI audit on the generated agent files.
        "kernel_verdict": _cell("file", "ci-postfactum", "not-applied"),
        # Subagent tool calls are invisible to the config here — nothing
        # to attach a scope rule to.
        "subagent_scope": _cell("unsupported", "none", "not-applied"),
        # Delivered write set vs declared write_scope: CI audit only.
        "delivery_receipt": _cell("file", "ci-postfactum", "not-applied"),
        "background":    _cell("prose", "none", "automatic"),
    },
    "kilo": {
        "agents":        _cell("file", "none", "automatic"),
        "read_only":     _cell("file", "permission-rule", "automatic"),
        "path_deny":     _cell("snippet", "permission-rule", "not-applied"),
        "lead_no_write": _cell("file", "permission-rule", "manual-selection"),
        "stop_hook":     _cell("unsupported", "none", "not-applied"),
        # conduct (spec 7.1): same as opencode — prose stages, CI verdict.
        "stage_gates":    _cell("prose", "none", "not-applied"),
        "kernel_verdict": _cell("file", "ci-postfactum", "not-applied"),
        "subagent_scope": _cell("unsupported", "none", "not-applied"),
        "delivery_receipt": _cell("file", "ci-postfactum", "not-applied"),
        "background":    _cell("prose", "none", "automatic"),
    },
    "dsh": {
        "agents":        _cell("prose", "none", "not-applied"),
        # Task-14 ruling (tag dsh-v0.2.0-rc.1): a ``toolFilter`` on the
        # subagent tool is applied to EVERY child — a read-only filter here
        # would deny writes to the implementers, contradicting the lead-only
        # contract. No snippet, no delivery.
        "read_only":     _cell("unsupported", "none", "not-applied"),
        "path_deny":     _cell("unsupported", "none", "not-applied"),
        "lead_no_write": _cell("prose", "none", "not-applied"),
        "stop_hook":     _cell("snippet", "hook", "not-applied"),
        # conduct (spec 7.1): the hook shape here is the user-level Stop
        # mount (dsh-v0.2.0-rc.1, unverified) — no PreToolUse ask form;
        # stage gates are prose, the verdict and receipt are CI-only.
        "stage_gates":    _cell("prose", "none", "not-applied"),
        "kernel_verdict": _cell("file", "ci-postfactum", "not-applied"),
        "subagent_scope": _cell("unsupported", "none", "not-applied"),
        "delivery_receipt": _cell("file", "ci-postfactum", "not-applied"),
        "background":    _cell("prose", "none", "automatic"),
    },
}


def unsupported_capabilities() -> dict[str, tuple[str, ...]]:
    """Capabilities that can never be CI-verified per harness: delivery is
    ``unsupported`` OR ``prose`` — neither is enforced by an artifact.
    ``profile_loader`` rejects mandatory enforcement of these."""
    return {
        harness: tuple(
            cap for cap in CAPABILITIES
            if HARNESS_CAPABILITIES[harness][cap]["delivery"] in ("unsupported", "prose")
        )
        for harness in HARNESSES
    }


def harness_report(
    profile: dict,
    rendered: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    """One row per (enabled harness, capability), profile order then
    CAPABILITIES order. ``artifact`` names the enforcing file: the
    scaffold-* agent glob for ``file`` (harnesses with an agent directory),
    the harness snippet for ``snippet``, empty otherwise; a cell with
    mechanism ``ci-postfactum`` (conduct, spec 7.1) names
    ``.scaffold/check-scaffold.py`` — the CI audit enforces it, not the
    runtime. A profile without ``harnesses`` yields ``[]``.

    ``rendered`` (optional keyword, final review) is the render output the
    report describes — the same ``{path: content}`` dict the orchestrator
    holds from the render step (SKILL.md init step 6 / update step 5 pass
    it). Given it, the report names a snippet artifact only when that path
    is really a key of ``rendered`` — ``snippet`` cells whose fragment had
    no data stay empty instead of pointing at a file nobody wrote — and the
    opencode ``lead_no_write`` row names the rendered ``default_agent``
    snippet beside the agent glob (the lead is SELECTED through opencode's
    config too). Without the argument (existing callers) every ``snippet``
    cell names the snippet path as before.
    """
    rows: list[dict[str, str]] = []
    for harness in profile.get("harnesses") or []:
        snippet_rendered = (
            None if rendered is None else SNIPPET_PATH[harness] in rendered
        )
        for cap in CAPABILITIES:
            cell = HARNESS_CAPABILITIES[harness][cap]
            delivery = cell["delivery"]
            if cell["mechanism"] == "ci-postfactum":
                # conduct (spec 7.1): a ci-postfactum cell is enforced by
                # the CI audit, not by a runtime config or agent file — its
                # artifact is the audit script, unconditionally (the
                # orchestrator always renders it, unlike the pasted
                # snippets).
                artifact = CHECK_SCRIPT_NAME
            elif delivery == "file":
                artifact = (
                    AGENT_DIR[harness] + "/" + AGENT_PREFIX + "*.md"
                    if harness in AGENT_DIR else ""
                )
                if (
                    harness == "opencode"
                    and cap == "lead_no_write"
                    and snippet_rendered
                ):
                    # The lead is SELECTED through opencode's config too
                    # (the default_agent snippet rendered beside the file).
                    artifact += f"; {SNIPPET_PATH[harness]} (default_agent)"
            elif delivery == "snippet":
                artifact = (
                    SNIPPET_PATH[harness]
                    if snippet_rendered is not False
                    else ""
                )
            else:
                artifact = ""
            rows.append({
                "harness": harness,
                "capability": cap,
                "delivery": delivery,
                "mechanism": cell["mechanism"],
                "activation": cell["activation"],
                "verification": cell["verification"],
                "artifact": artifact,
            })
    return rows


def _stop_hook_renders(profile: dict, harness: str) -> bool:
    """True when the harness's stop-hook snippet will actually render: the
    capability table delivers it by ``snippet`` AND the profile carries the
    build and test commands the hook chains (the same data gate
    :func:`render_snippets` applies). Pure, profile-only."""
    if (profile.get("readiness") or "standard") == "mvp":
        # Same readiness gate render_snippets applies: under mvp nothing is
        # rendered at all, so there is no stop-hook snippet to warn about.
        return False
    cell = HARNESS_CAPABILITIES[harness]["stop_hook"]
    if cell["delivery"] != "snippet":
        return False
    commands = (profile.get("stack") or {}).get("commands") or {}
    return bool(str(commands.get("build") or "").strip()) and bool(
        str(commands.get("test") or "").strip()
    )


def _conduct_renders(profile: dict) -> bool:
    """True when the conduct target opted in AND its files really render:
    not readiness mvp and neither ``task-card`` nor ``conduct`` itself
    absent from ``targets`` or human-skipped — the same gates the render
    applies (a skipped task-card drops both conduct files, a skipped
    conduct target means the human opted out again: warning about their
    fragments would be noise either way). Pure, profile-only: the
    render-side twin of the render gate, kept here because this module
    must not import ``render``."""
    if (profile.get("readiness") or "standard") == "mvp":
        return False
    if not conduct_active(profile):
        return False
    targets = [str(target) for target in profile.get("targets") or []]
    skipped = {
        str(entry.get("target"))
        for entry in profile.get("target_skips") or []
    }
    return (
        "task-card" in targets
        and "task-card" not in skipped
        and "conduct" not in skipped
    )


def harness_warnings(profile: dict) -> list[str]:
    """Adapter warnings for the run report (Task 12, design 8).

    Four kinds, all pure over the profile dict (no I/O):

    - one warning when ``claude-code`` is enabled but the ``claude-shim``
      target is not active — Claude Code does not read ``AGENTS.md``
      natively, so without the ``@AGENTS.md`` shim the generated rules
      never reach it. The target is inactive either when it is absent from
      ``profile["targets"]`` or when the human skipped it via a
      ``target_skips`` entry (an explicit skip is still an inactive shim).
    - one warning PER enabled harness whose stop-hook snippet actually
      renders (choice pinned by the final review: per harness, not one
      global line, so the warning names the harness it applies to): the
      hook executes the repo's build/test commands on every developer's
      machine (design 8) — a human decision at the report gate, never a
      silent one.
    - conduct (spec 12), when the conduct files really render: one warning
      on ``claude-code`` — the stage_gates fragment makes the PreToolUse
      hook execute the repo's python check script on every developer's
      machine; paste the fragment into the config only with the team's
      consent.
    - conduct, when no enabled harness carries a ``hook`` mechanism (the
      mechanism table's only hook harness is claude-code): stage
      enforcement is prose plus the CI check — the report must say so.

    No ``harnesses`` (or nothing to warn about) — ``[]``.
    """
    warnings: list[str] = []
    harnesses = [str(h) for h in profile.get("harnesses") or []]
    if "claude-code" in harnesses:
        targets = [str(target) for target in profile.get("targets") or []]
        skipped = {
            str(entry.get("target"))
            for entry in profile.get("target_skips") or []
        }
        if "claude-shim" not in targets or "claude-shim" in skipped:
            warnings.append(
                "claude-shim: Claude Code не читает AGENTS.md нативно — "
                "включи target claude-shim (@AGENTS.md shim), иначе "
                "сгенерированные правила агентов не действуют в Claude Code"
            )
    for harness in harnesses:
        if harness not in HARNESS_CAPABILITIES:
            continue
        if _stop_hook_renders(profile, harness):
            warnings.append(
                f"stop-hook: сниппет харнесса {harness} содержит хук Stop с "
                "командами stack.commands.build и stack.commands.test — "
                "хук исполняет команды репы на машине каждого разработчика; "
                "вставляй фрагмент в конфиг только с согласия команды"
            )
    if _conduct_renders(profile):
        if "claude-code" in harnesses:
            warnings.append(
                "conduct: сниппет claude-code содержит фрагмент stage_gates "
                "с хуком PreToolUse — хук исполняет python-скрипт репы "
                f"({CHECK_SCRIPT_NAME}) на машине каждого разработчика; "
                "вставляй фрагмент в конфиг только с согласия команды"
            )
        hook_harnesses = {
            h for (_rule, h), mechanism in RULE_MECHANISM.items()
            if mechanism == "hook"
        }
        if not set(harnesses) & hook_harnesses:
            warnings.append(
                "conduct: ни один включённый харнесс не умеет хук — "
                "принуждение стадий только проза и проверка CI"
            )
    return warnings


def orchestration_roles(profile: dict) -> list[str]:
    """Role names of the profile, normalized: absent/empty
    ``orchestration.roles`` means the full closed subordinate set, never an
    empty silent render (a client that names harnesses gets agents)."""
    roles = (profile.get("orchestration") or {}).get("roles") or []
    return [str(role) for role in roles] or list(DEFAULT_ROLES)


def agent_file_paths(profile: dict) -> list[dict[str, str]]:
    """Single source of the agent file set: ``[{"path": ..., "role": ...}]``.

    Per harness in ``profile["harnesses"]`` (profile order) whose
    ``agents`` delivery is ``file`` and which has an agent directory: one
    entry per orchestration role, plus the ``lead`` entry when the mode is
    ``lead-only`` and ``lead_no_write`` delivers by file. Under
    ``readiness: mvp`` → ``[]``. Everything that needs the agent file set
    (the AGENTS.md ``agent_files`` context, the render itself, skip
    records) reads from here — nothing computes the paths independently.
    """
    if (profile.get("readiness") or "standard") == "mvp":
        return []
    orchestration = profile.get("orchestration") or {}
    mode = str(orchestration.get("mode") or "single")
    roles = orchestration_roles(profile)
    out: list[dict[str, str]] = []
    for harness in profile.get("harnesses") or []:
        harness = str(harness)
        if harness not in AGENT_DIR:
            continue  # no agent directory (dsh): delivery is prose/snippet
        capabilities = HARNESS_CAPABILITIES[harness]
        if capabilities["agents"]["delivery"] != "file":
            continue
        for role in roles:
            out.append({
                "path": f"{AGENT_DIR[harness]}/{AGENT_PREFIX}{role}.md",
                "role": role,
            })
        if mode == "lead-only" and capabilities["lead_no_write"]["delivery"] == "file":
            out.append({
                "path": f"{AGENT_DIR[harness]}/{AGENT_PREFIX}{LEAD_ROLE}.md",
                "role": LEAD_ROLE,
            })
    return out


def _require_template(env: Environment, name: str) -> None:
    """Template-exists check for a role body include: an out-of-enum role
    name (the closed ``roles`` enum is the schema's job, the renderer must
    not silently render whatever slips through) would otherwise surface as
    a raw ``jinja2.TemplateNotFound`` mid-include. Raises
    :class:`HarnessError` naming the role template; ``render_all`` converts
    it to ``RenderError`` (one error type for the pipeline). The jinja2
    import is local on purpose: this module stays importable without
    jinja2 at module level (module header)."""
    from jinja2 import TemplateNotFound  # noqa: PLC0415 - see docstring

    try:
        env.get_template(name)
    except TemplateNotFound as exc:
        raise HarnessError(
            f"роль вне закрытого перечня: шаблон {name!r} не существует — "
            "orchestration.roles принимает только имена с телом "
            "harness/role-<role>.j2 (плюс lead)"
        ) from exc


def render_harness(env: Environment, ctx: dict[str, Any]) -> dict[str, str]:
    """Raw agent file contents (Task 10): {path: content}, frontmatter
    first, then the marker line, then the body — :func:`render_all` wraps
    each with the single-source header after the frontmatter.

    Reads from ``ctx`` exactly what ``_build_context`` defines:
    ``harnesses``, ``orchestration_mode``, ``orchestration_roles``,
    ``role_models``, ``summary_lines``, ``readiness``. The file set is
    :func:`agent_file_paths` applied to the context values — the same
    single source the AGENTS.md ``agent_files`` lines and the skip records
    use, so the three can never disagree. Under ``readiness: mvp`` returns
    ``{}`` (the skip record is render_skips' job).

    The jinja2 environment is an argument, not an import: this module stays
    importable without the render chain (module header).
    """
    profile_shape = {
        "readiness": str(ctx.get("readiness") or "standard"),
        "harnesses": list(ctx.get("harnesses") or []),
        "orchestration": {
            "mode": str(ctx.get("orchestration_mode") or "single"),
            "roles": [str(role) for role in ctx.get("orchestration_roles") or []],
        },
    }
    out: dict[str, str] = {}
    for entry in agent_file_paths(profile_shape):
        role = entry["role"]
        body_template = (
            LEAD_BODY_TEMPLATE if role == LEAD_ROLE
            else ROLE_BODY_TEMPLATE.format(role=role)
        )
        _require_template(env, body_template)
        out[entry["path"]] = env.get_template(AGENT_TEMPLATE).render(
            **ctx,
            harness=_HARNESS_BY_DIR[entry["path"].rpartition("/")[0]],
            role=role,
            body_template=body_template,
        )
    return out


def render_snippets(env: Environment, ctx: dict[str, Any]) -> dict[str, str]:
    """Raw snippet file contents (Task 11): ``{path: content}``, marker line
    first — :func:`~generators.render.render_all` wraps each with the
    single-source header like any other plain-markdown target.

    One file per enabled harness that has at least one fragment; which
    fragments a snippet carries follows only the capability table
    (``delivery == "snippet"``) and the data (``deny_zones``,
    ``orchestration_mode``, ``stack_build`` / ``stack_test`` /
    ``arch_command``; conduct: the ``conduct_rendered`` flag and the IR's
    ``hook`` / ``action.ask`` rules), in CAPABILITIES order. The JSON
    fragments are built by the template's ``tojson`` filter, so a fenced
    block is always valid JSON. Under ``readiness: mvp`` returns ``{}``
    (the skip record is render_skips' job, same convention as
    :func:`render_harness`).

    Reads from ``ctx`` exactly what ``_build_context`` defines. The jinja2
    environment is an argument, not an import (module header).
    """
    if str(ctx.get("readiness") or "standard") == "mvp":
        return {}
    deny_zones = [str(zone) for zone in ctx.get("deny_zones") or []]
    mode = str(ctx.get("orchestration_mode") or "single")
    build = str(ctx.get("stack_build") or "")
    test = str(ctx.get("stack_test") or "")
    arch = str(ctx.get("arch_command") or "")
    # conduct (Task 3, spec 7.2): the fragments read the conduct flags and
    # the IR built once in render (_build_context) — the hook dict and the
    # ask actions are reused, never recomputed here.
    conduct_on = bool(ctx.get("conduct_rendered"))
    conduct_ir = ctx.get("conduct_ir") or {}
    hook = conduct_ir.get("hook")
    ask_actions = [
        action
        for rule in conduct_ir.get("rules") or []
        if rule.get("id") == "action.ask"
        for action in rule.get("actions") or []
    ]
    out: dict[str, str] = {}
    for harness in ctx.get("harnesses") or []:
        harness = str(harness)
        capabilities = HARNESS_CAPABILITIES.get(harness)
        if capabilities is None:
            continue
        fragments: list[dict[str, Any]] = []
        for cap in CAPABILITIES:
            # Default gate is the capability table (delivery "snippet").
            # One explicit exception: opencode's lead_no_write cell delivers
            # by file (the scaffold-lead agent, Task 10) but the lead is
            # SELECTED through opencode's own config — the default_agent
            # pointer is exactly the snippet kind of restriction (controller
            # ruling on the task table; the capability cell stays "file",
            # Task 9's golden pins it).
            if capabilities[cap]["delivery"] != "snippet" and not (
                cap == "lead_no_write" and harness == "opencode"
            ):
                continue
            data = _snippet_fragment(
                cap,
                harness,
                deny_zones=deny_zones,
                mode=mode,
                build=build,
                test=test,
                arch=arch,
                conduct_on=conduct_on,
                ask_actions=ask_actions,
                hook=hook,
            )
            if data is None:
                continue
            fragments.append({
                "capability": cap,
                "target": CONFIG_PATH.get(harness, DSH_CONFIG_HINT),
                "target_note": (
                    "вставка — два файла: hooks-файл (JSON в формате "
                    "Claude Code; путь в configPath выбираешь сам, "
                    "относительный резолвится от cwd запуска DSH) и строка "
                    "`- insert:` в патче профиля пользователя DSH "
                    f"({DSH_CONFIG_HINT}), не файл репы; форма — по "
                    "документации тега dsh-v0.2.0-rc.1, не проверена на "
                    "текущем теге"
                    if harness == "dsh"
                    else ""
                ),
                "data": data,
            })
        if not fragments:
            continue  # no applicable fragment -> no file at all
        out[SNIPPET_PATH[harness]] = env.get_template(SNIPPET_TEMPLATE).render(
            **ctx,
            harness=harness,
            fragments=fragments,
        )
    return out
