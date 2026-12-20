"""Deterministic renderer: approved profile + jinja2 templates -> file contents.

``render_all`` returns everything in memory (``{path: content}``); it never
touches the filesystem -- writing files and the manifest is the manifest/update
module's job (T5). No LLM, no repo access beyond the given profile, scan draft
and extra analyzer context.

Strict undefined: a profile field a template needs but the profile lacks is a
hard RenderError naming the template, not an empty spot in the output.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jinja2.exceptions import UndefinedError

from generators.harness import (
    AGENT_DIR,
    AGENT_PREFIX,
    CONFIG_PATH,
    SNIPPET_DIR,
    SNIPPET_PATH,
    SNIPPET_TEMPLATE,
    HarnessError,
    _deny_glob,
    agent_file_paths,
    orchestration_roles as harness_orchestration_roles,
    render_harness,
    render_snippets,
)
from generators.conduct import (
    CONDUCT_IR_TEMPLATE,
    CONDUCT_MD_PATH,
    CONDUCT_TARGET,
    ConductError,
    build_ir,
    conduct_active,
)
from generators.paths import (
    CHECK_SCRIPT_NAME,
    CONDUCT_IR_NAME,
    SCAFFOLD_README_NAME,
)
from generators.preserved import code_fence_flags

# Analyzer version stamped into the contracts-map provenance note (slice E):
# the renderer does not run the analyzer — the version travels with the
# inventory the skill passes in, so the map records what produced it.
from analyzers.contracts import ANALYZER_VERSION as CONTRACTS_ANALYZER_VERSION

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"

# Canonical template version for the generated-file marker (contract 3).
# The marker renders as "v" + this constant. Bumped 0.3.0 -> 0.4.0 by the
# plugin move and the orchestration slice: the skill now ships as a plugin,
# `ai/orchestration.md` is an opt-in target and AGENTS.md gains the
# `## Роли` section in `lead-only` mode; the AGENTS.md startup budget is
# lowered to 200 lines; the module index drops the Description column and
# the reading-order paragraph renders on demand; vendor/stack names moved
# out of the templates into profile fields; the task card gained the
# decision/state rows and the metric rows; `kilo_paths.py` moved into the
# plugin with an atomic write and exit code 3 on an unsupported config
# format. Client update flow reads the marker to distinguish a planned
# template change (v bump + changelog) from a drifted hand edit.
# Bumped 0.4.0 -> 0.4.1 by the opencode permission fix and the attempt
# fencing: the opencode agent files carry the singular `permission:` map
# instead of the `permissions:` list (the fork does not parse the list: its
# restrictions are silently absent); a report is accepted only with the
# card's `attempt` and `decision_revision`; a subagent that returned no
# report makes the lead learn what the attempt left before a new attempt
# and escalate rather than start a second writer; after compaction
# docs-reader returns the working set, not a summary alone.
# Bumped 0.4.1 -> 0.5.0 by the conduct target: the opt-in regulation
# `ai/conduct.md` and the machine IR `.scaffold/conduct.runtime.json`
# join the render (conduct-runtime.j2 serves the IR; AGENTS.md gains the
# one-line write gate in Session Start); `ai/conduct.md` counts into the
# process-frame budget. A new opt-in target is a minor version bump.
TEMPLATE_VERSION = "0.5.0"

# (output path relative to the client repo root, template file).
# Order is also the canonical generation order; the manifest module (T5)
# reuses this mapping for the per-file `template` column.
# Conduct (opt-in target): template of the prose regulation (the IR
# template lives in generators/conduct.py as CONDUCT_IR_TEMPLATE — one
# source for render, manifest and the marker).
CONDUCT_TEMPLATE = "conduct.j2"

RENDER_TARGETS: tuple[tuple[str, str], ...] = (
    ("AGENTS.md", "agents-md.j2"),
    ("ai/module-index.md", "module-index.j2"),
    ("docs/_index.md", "docs-map.j2"),
    ("ai/risks.md", "risks.j2"),
    ("ai/owners.md", "owners.j2"),
    ("ai/build.md", "build.j2"),
    ("ai/testing.md", "testing.j2"),
    ("ai/granularity.md", "granularity.j2"),
    ("ai/workflow.md", "workflow.j2"),
    ("ai/review.md", "review.j2"),
    ("ai/evidence.md", "evidence.j2"),
    ("docs/tasks/task-card.template.md", "task-card.j2"),
    ("ai/orchestration.md", "orchestration.j2"),
    # Conduct (opt-in target): the prose regulation. The machine IR
    # (.scaffold/conduct.runtime.json) is NOT a RENDER_TARGETS entry — it
    # has no single-source header (JSON has no comments; the `generated`
    # key of the document is the contract-3 marker), so it is rendered by
    # a dedicated block in :func:`render_all` (check-script precedent).
    (CONDUCT_MD_PATH, CONDUCT_TEMPLATE),
)

# Scoped-rules targets (T16, opt-in): one file per system (not per module),
# boundaries/forbidden zones compiled into the vendor's scoped-rules format.
CURSOR_RULES_PATH = ".cursor/rules/scaffold.mdc"
COPILOT_INSTRUCTIONS_PATH = ".github/instructions/scaffold.instructions.md"

# Knowledge layer (T18, opt-in): repo-root frames a human fills in.
ARCHITECTURE_MD_PATH = "ARCHITECTURE.md"
DOMAIN_MD_PATH = "DOMAIN.md"

# Opt-in targets (slice B, T16; knowledge layer T18): rendered only when the
# target name appears in profile `targets` — a human decision at the gate.
# Value is (output path relative to the client repo root, template file,
# vendor). ``vendor=True`` marks filenames owned by another vendor's
# convention
# (CLAUDE.md for Claude Code) that the repo may already use hand-written;
# those templates carry the "vendor-shim" note in the marker line. The
# scoped-rules targets (T16) write files vendor tooling expects to be
# generated (no vendor note; frontmatter first, marker right after it —
# see :func:`_with_header_after_frontmatter`).
OPTIONAL_TARGETS: dict[str, tuple[str, str, bool]] = {
    "claude-shim": ("CLAUDE.md", "claude-shim.j2", True),
    "cursor-rules": (CURSOR_RULES_PATH, "cursor-rules.j2", False),
    "copilot-instructions": (
        COPILOT_INSTRUCTIONS_PATH,
        "copilot-instructions.j2",
        False,
    ),
    "architecture": (ARCHITECTURE_MD_PATH, "architecture.j2", False),
    "glossary": (DOMAIN_MD_PATH, "glossary.j2", False),
}

# ADR template (T18, opt-in): the path is per-profile (slug from meta.name),
# so unlike architecture/glossary it cannot sit in the static
# OPTIONAL_TARGETS mapping — it is rendered by a dedicated block in
# :func:`render_all`.
ADR_TEMPLATE = "adr-template.j2"
ADR_DIR = "docs/decisions"

# Intake dir of the risks one-model (T22): canonical location the risks
# template names, owned by the methodology — not a render target, but
# single-source headers may point at it (dont-write lists). Golden pointer
# validation allowlists exactly these canonical directories (see
# CANONICAL_POINTER_DIRS in the test suite contract).
RISKS_INTAKE_DIR = "docs/wiki/todo/risks/"

# Allowlist of valid NON-target pointer destinations for single-source
# headers: canonical directories the methodology owns (pseudo-paths with a
# trailing slash, not files the renderer writes). Anything a dont-write
# entry points at must be either a registered target path or listed here —
# the golden pointer test enforces it.
CANONICAL_POINTER_DIRS = (RISKS_INTAKE_DIR,)
ADR_PURPOSE = (
    "ADR: decision record frame — context, decision, consequences, alternatives"
)

# On-demand client skills (T19, opt-in): one skeleton per name in profile
# `on_demand_skills`, written to .agents/skills/<name>/SKILL.md. Deliberately
# NOT a RENDER_TARGETS/OPTIONAL_TARGETS entry: those map one target name to
# one static path, while the skills-pack renders N files whose paths come
# from a profile list. What IS reused from OPTIONAL_TARGETS is the gate
# semantics: explicit "on-demand-skills" in profile `targets` is the human
# consent at the profile gate, and without the opt-in nothing renders and
# no skip record is left (claude-shim precedent).
SKILLS_DIR = ".agents/skills"
SKILL_SKELETON_TEMPLATE = "skill-skeleton.j2"
ON_DEMAND_SKILLS_TARGET = "on-demand-skills"
# Agent Skills spec: frontmatter `name` is lowercase-kebab, max 64 chars.
AGENT_SKILLS_NAME_LIMIT = 64

# Rendered only on explicit conventions.contracts_map == "generate"|"pointer"
# (S-канон CRPT/research: такого файла в методологиях нет; дефолт — не создавать
# второй индекс контрактов).
CONTRACTS_MAP_PATH = "ai/contracts-map.md"

# Nested per-module AGENTS.md (subtree scoping): rendered per profile module
# that carries non-empty `rules`, when the `module-agents` target is on.
MODULE_AGENTS_TEMPLATE = "module-agents.j2"

# Skip reasons (spec §12, verbatim): one shared reason per file. Without
# the target the whole regulation is opt-in; with a skipped task-card the
# write gate has no cards to read, so both files drop with the same
# concrete reason (the loader rejects the contradiction — this is the
# render-side reflection of it).
CONDUCT_SKIP_REASON = (
    "не рендерится по умолчанию: опт-ин — добавь conduct в targets, "
    "если регламент с машинным принуждением нужен"
)
CONDUCT_TASK_CARD_REASON = "не рендерится: conduct требует task-card"

# Per-runtime agent definition files (Task 10): dynamic paths computed by
# generators.harness.agent_file_paths from the profile; the template name is
# recorded in the manifest and printed in the marker line. The per-role body
# templates (harness/lead.j2, harness/role-*.j2) are includes of this one —
# the manifest recognises outputs by AGENT_TEMPLATE alone.
HARNESS_AGENT_TEMPLATE = "harness/agent.j2"

# Per-runtime snippets (Task 11): static paths (generators.harness.SNIPPET_PATH,
# one .scaffold/harness/<harness>.md per enabled harness with at least one
# snippet-delivery fragment). The template name is recorded in the manifest
# and printed in the marker line — single constant, same convention as
# HARNESS_AGENT_TEMPLATE.
HARNESS_SNIPPET_TEMPLATE = SNIPPET_TEMPLATE

# Directory pseudo-path the MVP skip record lands on when the profile names
# harnesses (agent files and snippets alike are harness outputs; the
# convention is the docs/decisions/ one: a trailing slash, not a file).
HARNESS_OUTPUTS_DIR = f"{SNIPPET_DIR}/"

# One-line purpose per generated file, used in AGENTS.md Navigation.
# Non-inferable only in the sense of pointing at the generated layer; no
# repo-structure retelling is allowed in AGENTS.md.
GENERATED_PURPOSE = {
    "AGENTS.md": "this file: session start, commands, boundaries, navigation, definition of done",
    "ai/module-index.md": "module map: paths, kinds, boundaries",
    "docs/_index.md": "documentation map: what to read when, redirects",
    CONTRACTS_MAP_PATH: "API contract docs: path, domain, status",
    "ai/risks.md": "known risks: intake -> thematic sections, triad where / consequence / check",
    "ai/owners.md": "owners and approval points: area, owner, where to agree",
    "ai/build.md": "build/lint/generation commands and generated-code policy",
    "ai/testing.md": "test taxonomy: minimal relevant checks, full-run policy",
    "ai/granularity.md": "task granularity: decomposition levels, size thresholds, agent handoff",
    "ai/workflow.md": "workflow pipeline: stages, artifacts, skip rules, artifact lifecycle",
    # Процессные каркасы (адаптация универсального регламента): policy —
    # non-inferable факты из профиля, генератор регламент не выдумывает.
    "ai/review.md": "process and review: closure, TDD, levels, statuses, delegation, security",
    "ai/evidence.md": "evidence registry: claims, input version, handoff; a-proto claims honest statuses",
    "docs/tasks/task-card.template.md": "task contract card: goal, scope, acceptance; filled per task, not inferred",
    "ai/orchestration.md": "orchestration: roles, handoff contract, ledger, parallel execution",
    # Conduct (opt-in): the prose regulation rendered from the IR.
    CONDUCT_MD_PATH: (
        "agent regulation: what is enforced where, stages, write rules, incidents"
    ),
    # Not a RENDER_TARGETS entry (vendor-shim, slice B); used only for the
    # single-source header — Navigation iterates RENDER_TARGETS, so this key
    # never leaks into AGENTS.md.
    "CLAUDE.md": "vendor-shim: @AGENTS.md pointer for Claude Code",
    # Not RENDER_TARGETS entries either (scoped rules, T16, opt-in): used
    # only for the single-source header — Navigation iterates RENDER_TARGETS,
    # so these keys never leak into AGENTS.md.
    CURSOR_RULES_PATH: (
        "scoped Cursor rules: boundaries and forbidden zones for globs-matched files"
    ),
    COPILOT_INSTRUCTIONS_PATH: (
        "scoped Copilot instructions: boundaries and forbidden zones for applyTo globs"
    ),
    # Knowledge layer (T18, opt-in).
    ARCHITECTURE_MD_PATH: (
        "architecture frame: system context, components and links, decisions"
    ),
    DOMAIN_MD_PATH: "domain glossary: terms and definitions",
    # Not a RENDER_TARGETS entry either (CI pack, T15): rendered by
    # generators/enforce.py; the key feeds the single-source header only —
    # Navigation iterates RENDER_TARGETS, so it never leaks into AGENTS.md.
    # Dative case: the .py header reads "источник по <purpose>" and this
    # key never reaches Navigation (not a RENDER_TARGETS entry).
    CHECK_SCRIPT_NAME: (
        "CI-проверке сгенерированного слоя: живые ссылки навигации, "
        "резолв команд профиля, неизменность файлов манифеста"
    ),
    # Not RENDER_TARGETS entries either (harness snippets, Task 11):
    # rendered by generators.harness.render_snippets for every enabled
    # harness with at least one snippet-delivery fragment; the keys feed the
    # single-source header only — Navigation iterates RENDER_TARGETS, so
    # these never leak into AGENTS.md.
    **{
        path: (
            f"harness snippets ({harness}): готовые JSON-фрагменты для "
            f"вставки в {CONFIG_PATH.get(harness, 'профиль пользователя DSH')}"
        )
        for harness, path in SNIPPET_PATH.items()
    },
}

# docs/_index.md is rendered only for docs_layout == "recommended". With
# "existing" the client already has a docs wiki; the adapter never creates
# a map in someone else's docs root.
DOCS_MAP_PATH = "docs/_index.md"
DOCS_MAP_SKIP_REASON = "скипнуто: карта документации существует"

AGENTS_MD_PATH = "AGENTS.md"

# Context budget (T14): the spec caps always-on agent context at 200 lines.
# Advisory only — an over-limit render still succeeds; the warning lands in
# the run report (:func:`measure_context_budget`). AGENTS.md is the only
# always-on file, so it is the only one budgeted.
CONTEXT_LINES_LIMIT = 200

# Process frames (review / evidence / task-card, opt-in): not always-on, but
# loaded on task start when opted in. Their combined size is reported as a
# per-run hint (process_warning), separately from AGENTS.md — never a hard
# error, never merged into the always-on budget.
PROCESS_CONTEXT_LINES_LIMIT = 300

# Process-frame paths for the combined budget hint.
PROCESS_FRAME_PATHS = (
    "ai/review.md",
    "ai/evidence.md",
    "ai/orchestration.md",
    "docs/tasks/task-card.template.md",
    "ai/conduct.md",
)

# Per-harness agent directories come from the capability table
# (generators.harness.AGENT_DIR); the per-harness startup estimate in
# :func:`measure_context_budget` counts the ``scaffold-*`` agents in each
# directory (a harness's startup context is AGENTS.md plus the front-matter
# metadata of its scaffold-* agents).

# Size cap for the single-source map (.scaffold/README.md). The map is one
# line per mapped target (`path: источник (-> src)`), no prose, inside the
# two-line header. Measured base: 13 RENDER_TARGETS today → ~13 map lines +
# 4 header/blank lines ≈ 20. Cap = 60 leaves ~3x headroom (targets grow),
# yet still catches accidental multi-line entries or prose additions. Not
# tuned to the exact current size on purpose — the test only checks the cap
# holds, so it keeps catching future bloat.
SCAFFOLD_README_LINES_LIMIT = 60

# Token estimate heuristic: tokens ~= chars / 4. No tokenizer dependency.
CONTEXT_TOKENS_CHARS_PER_TOKEN = 4

# Render-target paths per profile `targets` capability name. target_skips
# (ISSUES #6, S-4) address targets by these names; the enum covers every
# entry of RENDER_TARGETS.
TARGET_PATHS: dict[str, tuple[str, ...]] = {
    "agents-md": (AGENTS_MD_PATH,),
    "module-index": ("ai/module-index.md",),
    "contracts-map": (CONTRACTS_MAP_PATH,),
    "docs-map": (DOCS_MAP_PATH,),
    "risks": ("ai/risks.md",),
    "owners": ("ai/owners.md",),
    "build": ("ai/build.md",),
    "testing": ("ai/testing.md",),
    "granularity": ("ai/granularity.md",),
    "workflow": ("ai/workflow.md",),
    "review": ("ai/review.md",),
    "evidence": ("ai/evidence.md",),
    "task-card": ("docs/tasks/task-card.template.md",),
    "orchestration": ("ai/orchestration.md",),
    # A human target_skips entry for conduct skips both files: the prose
    # regulation alone, without its machine IR, is not the target.
    CONDUCT_TARGET: (CONDUCT_MD_PATH, CONDUCT_IR_NAME),
    "architecture": (ARCHITECTURE_MD_PATH,),
    "glossary": (DOMAIN_MD_PATH,),
    # adr-template resolves per profile (slug from meta.name) — handled
    # separately in render_skips; kept here with an empty tuple so the
    # name is a valid target_skips key.
    "adr-template": (),
    # on-demand-skills expands to one .agents/skills/<name>/SKILL.md per
    # profile `on_demand_skills` name — resolved per profile in
    # render_skips; empty tuple keeps the name a valid target_skips key.
    ON_DEMAND_SKILLS_TARGET: (),
    # module-agents expands to one <module>/AGENTS.md per profile module
    # with non-empty rules — the paths are dynamic, so a static tuple here
    # is impossible; resolved per profile in render_skips (adr-template /
    # on-demand-skills convention), and the empty tuple keeps the name a
    # valid target_skips key.
    "module-agents": (),
    "claude-shim": ("CLAUDE.md",),
    "cursor-rules": (CURSOR_RULES_PATH,),
    "copilot-instructions": (COPILOT_INSTRUCTIONS_PATH,),
}

# Readiness MVP (S-канон CRPT Strict MVP; ETH: короткий always-on контекст
# дешевле и не хуже): рендер только этих путей, остальное — skip-записи.
MVP_PATHS = frozenset({AGENTS_MD_PATH, "ai/module-index.md"})
MVP_SKIP_REASON = "скипнуто: readiness mvp — таргет вне минимального набора"

# Single-source headers (T25): for every generated file a second HTML comment
# right after the contract-3 marker — what the file is the source of (text
# reused from GENERATED_PURPOSE) and what must NOT be written into it, each
# with a pointer to the generated file where that content belongs. Separate
# map from GENERATED_PURPOSE because the "do not write" list is additional
# data; golden tests keep the two maps consistent (keys of SINGLE_SOURCE must
# be registered targets). Adding a target = one entry here + one in
# RENDER_TARGETS + one in GENERATED_PURPOSE.
SINGLE_SOURCE: dict[str, tuple[tuple[str, str], ...]] = {
    AGENTS_MD_PATH: (
        ("карту модулей", "ai/module-index.md"),
        ("карту документации", DOCS_MAP_PATH),
        ("реестр рисков", "ai/risks.md"),
        ("декомпозицию задач", "ai/granularity.md"),
        ("конвейер", "ai/workflow.md"),
    ),
    "ai/module-index.md": (
        ("карту документации", DOCS_MAP_PATH),
        ("владельцев зон и точки согласования", "ai/owners.md"),
        ("декомпозицию задач", "ai/granularity.md"),
        ("конвейер", "ai/workflow.md"),
    ),
    DOCS_MAP_PATH: (
        ("карту модулей", "ai/module-index.md"),
        ("команды сборки и генерации", "ai/build.md"),
    ),
    CONTRACTS_MAP_PATH: (
        ("карту документации", DOCS_MAP_PATH),
    ),
    "ai/risks.md": (
        ("владельцев зон и точки согласования", "ai/owners.md"),
        # Intake-каталог — канонический псевдопуть (CANONICAL_POINTER_DIRS),
        # не render-таргет: файлы intake ведёт человек.
        ("неструктурированные находки", RISKS_INTAKE_DIR),
    ),
    "ai/owners.md": (
        ("описания модулей", "ai/module-index.md"),
    ),
    "ai/build.md": (
        ("таксономию тестов", "ai/testing.md"),
    ),
    "ai/testing.md": (
        ("команды сборки и генерации", "ai/build.md"),
    ),
    # Гейт-столбец пирамиды — указатель на точку согласования, не её пересказ.
    "ai/granularity.md": (
        ("владельцев зон и точки согласования", "ai/owners.md"),
    ),
    # Этапы конвейера ссылаются на команды и проверки, но не пересказывают их.
    "ai/workflow.md": (
        ("команды сборки и генерации", "ai/build.md"),
        ("таксономию тестов", "ai/testing.md"),
    ),
    # Процессные каркасы: регламент и evidence живут в профиле (process/
    # review/evidence/escalation/security), не в корневых файлах; карточка
    # задачи не пересказывает регламент.
    "ai/review.md": (
        ("конвейер", "ai/workflow.md"),
        ("реестр evidence", "ai/evidence.md"),
    ),
    "ai/evidence.md": (
        ("статусы утверждений и задач", "ai/review.md"),
    ),
    "docs/tasks/task-card.template.md": (
        ("регламент разработки и ревью", "ai/review.md"),
        ("реестр evidence", "ai/evidence.md"),
    ),
    # Контракт handoff не пересказывает регламент разработки и ревью.
    "ai/orchestration.md": (
        ("регламент разработки и ревью", "ai/review.md"),
    ),
    # Регламент conduct не пересказывает регламент разработки и ревью,
    # реестр evidence, оркестрацию и карточку — только указывает на них
    # (spec §12). Сам IR в SINGLE_SOURCE не входит: JSON-шапки у него нет.
    CONDUCT_MD_PATH: (
        ("регламент разработки и ревью", "ai/review.md"),
        ("реестр evidence", "ai/evidence.md"),
        ("контракт оркестрации", "ai/orchestration.md"),
        ("карточку задачи", "docs/tasks/task-card.template.md"),
    ),
    "CLAUDE.md": (
        ("агентские правила", AGENTS_MD_PATH),
    ),
    # Scoped rules (T16) — вендорский срез границ: не пересказывать карту
    # модулей и корневые агентские правила.
    CURSOR_RULES_PATH: (
        ("карту модулей", "ai/module-index.md"),
        ("агентские правила", AGENTS_MD_PATH),
    ),
    COPILOT_INSTRUCTIONS_PATH: (
        ("карту модулей", "ai/module-index.md"),
        ("агентские правила", AGENTS_MD_PATH),
    ),
    # Knowledge layer (T18) — каркасы не пересказывают карту модулей и
    # друг друга: глоссарий и ADR не описывают систему.
    ARCHITECTURE_MD_PATH: (
        ("карту модулей", "ai/module-index.md"),
    ),
    DOMAIN_MD_PATH: (
        ("системный контекст и компоненты", ARCHITECTURE_MD_PATH),
    ),
    # Harness snippets (Task 11) — вставляются в конфиг рантайма, не в
    # репу: агентские правила остаются в AGENTS.md.
    **{
        path: (("агентские правила", AGENTS_MD_PATH),)
        for path in SNIPPET_PATH.values()
    },
}


class RenderError(ValueError):
    """Template rendering failed (missing profile field or bad template)."""


# json.dumps policy for every ``tojson`` in every template (final review):
# jinja2's htmlsafe_json_dumps escapes ``>``/``&``/``<`` (a hook command in a
# "ready-to-paste" snippet renders unreadably as ``1&2``) and sorts
# keys (fragment order stops matching the capability order). Plain dumps,
# insertion order, non-ASCII kept — the templates emit fenced JSON for
# config files and Python source, never HTML.
def _json_dumps(value: Any, **kwargs: Any) -> str:
    kwargs["sort_keys"] = False
    kwargs["ensure_ascii"] = False
    return json.dumps(value, **kwargs)


def _tojson_plain(value: Any, indent: int | None = None) -> str:
    """Env-level ``tojson`` override: :func:`_json_dumps` without the
    HTML-safe replaces jinja2's own ``do_tojson`` hardwires (they run on
    the policy function's return value in jinja2 3.x, so the policy alone
    cannot remove them). Valid JSON in, valid JSON out."""
    return _json_dumps(value, **({} if indent is None else {"indent": indent}))


def apply_json_policy(env: Environment) -> None:
    """Apply the JSON dump policy to an environment (final review):
    ``env.policies['json.dumps_function']`` — a ``json.dumps`` wrapper with
    ``sort_keys=False, ensure_ascii=False`` — plus the ``tojson`` filter
    override that bypasses the HTML-safe replaces. Called for every
    environment that renders templates (render_all, the CI check script),
    so every ``tojson`` in every template produces readable, valid JSON.
    """
    env.policies["json.dumps_function"] = _json_dumps
    env.policies["json.dumps_kwargs"] = {}
    env.filters["tojson"] = _tojson_plain


# Keys every risk entry needs: the triad renders verbatim, so a finding
# without any of them would crash StrictUndefined with a message naming the
# template but not the broken finding.
_FINDING_REQUIRED_KEYS = ("id", "symptom", "cause", "fix", "status")


# Cell cap for untrusted contracts-map strings (slice E constraint: values
# coming from the repo are bounded, same spirit as the analyzer's own cap).
_MD_CELL_LIMIT = 80


# Diagnostics per inventory entry are joined into one table cell; beyond
# this cap the tail collapses into a single ellipsis marker (the full list
# stays in the analyzer output and the skill run report — the map stays a
# table, not a log).
_DIAGNOSTICS_CELL_CAP = 3


def _md_cell(text: str) -> str:
    """Untrusted repo string -> safe single-line markdown table cell fragment.

    Escapes table-breaking pipes, flattens newlines (an inline pipe or a
    line break inside a cell would corrupt the contracts-map table), bounds
    the length. Escaping happens after truncation so a truncated escape
    sequence can never dangle.
    """
    return (
        text[:_MD_CELL_LIMIT].replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()
    )


def _diagnostics_cell(items: list) -> list[str]:
    """Escaped diagnostics bounded to the cell cap (first N + «…» marker)."""
    cells = [_md_cell(str(item)) for item in items]
    if len(cells) > _DIAGNOSTICS_CELL_CAP:
        return cells[:_DIAGNOSTICS_CELL_CAP] + ["…"]
    return cells


def _path_cell(text: str) -> str:
    """Path cell: same escaping/bound as any cell, plus an ellipsis marker
    when the bound actually truncated — a silently clipped path would look
    like a real (wrong) path."""
    cell = _md_cell(text)
    return cell + "…" if len(text) > _MD_CELL_LIMIT else cell


def _validate_findings(findings: list) -> None:
    """Fail loud on an incomplete scan finding.

    Findings seed the profile's `risks` at the init gate — silently dropping
    one would lose interview results at a human gate, so an incomplete entry
    is a RenderError naming the missing keys and the finding, not a skip.
    """
    for finding in findings:
        missing = [
            key
            for key in _FINDING_REQUIRED_KEYS
            if not str((finding or {}).get(key, "")).strip()
        ]
        if missing:
            raise RenderError(
                f"risks: finding неполный — нет {', '.join(missing)} "
                f"(finding {str((finding or {}).get('id', '?'))!r}); "
                "триада symptom/cause/fix плюс id и status обязательны — "
                "дополни находку на гейте профиля"
            )


# The single-source map (which target feeds from which source file) is no
# longer embedded in generated file bodies: the compact-frames change moved
# it into a generated .scaffold/README.md (the map file). Generated .md
# files carry only a one-line provenance on line 2. The .py check script
# (CI, not a content file) keeps its explanatory header — it is code, not
# client context; shrinking it would cost debuggability, not tokens.


def header_for(
    path: str,
    purpose: str | None = None,
    dont_write: tuple[tuple[str, str], ...] | None = None,
) -> str:
    """Single-source header block (T25) for a generated file.

    Rendered right after the contract-3 marker. Two shapes:

    - ``.md`` / ``.mdc`` (client content files): a ONE-LINE provenance
      ``<!-- single-source: править профиль (.scaffold/scaffold.profile.yaml) -->``.
      The purpose and the «сюда НЕ писать» map no longer live in the body —
      they are generated into ``.scaffold/README.md`` (the SCAFFOLD_README
      map). Compactness (task): a client agent reads a file without extra
      header explanation; the map is one file, not N headers.
    - ``.py`` (T15 check script — CI code, not client content): keeps the
      explanatory header with purpose and «сюда НЕ писать», python-comment
      syntax. Shrinking it is out of scope (CI code must stay debuggable).

    ``purpose`` / ``dont_write`` override the maps for per-instance targets.
    Any other extension is a RenderError.
    """
    ext = Path(path).suffix
    if ext in (".md", ".mdc"):
        fmt = "md"
    elif ext == ".py":
        fmt = "py"
    else:
        raise RenderError(
            f"single-source header for {path}: нет формата шапки для "
            f"расширения {ext!r} — добавь ветку в header_for"
        )
    if fmt == "py":
        if purpose is None:
            if path not in GENERATED_PURPOSE:
                raise RenderError(
                    f"single-source header for {path}: нет записи в GENERATED_PURPOSE"
                )
            purpose = GENERATED_PURPOSE[path]
        if dont_write is None:
            dont_write = SINGLE_SOURCE.get(path, ())
        head = f"# single-source: этот файл — источник по {purpose}"
        if not dont_write:
            return head
        items = "; ".join(f"{what} (-> {where})" for what, where in dont_write)
        return f"{head};\n#     сюда НЕ писать: {items}"
    # .md / .mdc: one-line provenance, no purpose, no map in the body.
    return "<!-- single-source: править профиль (.scaffold/scaffold.profile.yaml) -->"


def with_single_source_header(content: str, path: str, **kwargs: Any) -> str:
    """Insert the single-source header right after the contract-3 marker
    (first line), so the header always lands on line 2 regardless of the
    template. Templates stay header-free: SINGLE_SOURCE in this module is
    the one source of truth. Content without the contract-3 marker on
    line 1 is a template bug — RenderError naming the target, never a
    header silently glued onto unmarked content.

    Public name on purpose: generators/enforce.py imports it for the
    check script, so this is a cross-module contract, not a private
    helper.
    """
    marker, _sep, rest = content.partition("\n")
    if "scaffold: generated v" not in marker:
        raise RenderError(
            f"{path}: контракт-3 маркер не найден в строке 1 — "
            "single-source шапку некуда вставлять (шаблон сломан)"
        )
    header = header_for(path, **kwargs)
    if not rest.startswith("\n"):
        rest = f"\n{rest}"
    return f"{marker}\n{header}{rest}"


def _with_header_after_frontmatter(content: str, path: str, **kwargs: Any) -> str:
    """Marker + single-source header for frontmattered targets (T16:
    ``.mdc`` / ``.instructions.md`` — vendor frontmatter parsers require
    ``---`` on line 1, so the marker block cannot be line 1). The template
    carries the marker as its first line right after the closing ``---``;
    this wrapper inserts the single-source header after that marker. Files
    without frontmatter fall through to the plain line-1 insertion.
    """
    lines = content.splitlines(keepends=True)
    if lines and lines[0].strip() == "---":
        end = next(
            (i for i in range(1, len(lines)) if lines[i].strip() == "---"),
            None,
        )
        if end is None:
            raise RenderError(
                f"{path}: незакрытый frontmatter — нет закрывающего '---', "
                "маркер и шапку некуда ставить (шаблон сломан)"
            )
        frontmatter = "".join(lines[: end + 1])
        rest = "".join(lines[end + 1:])
        return frontmatter + with_single_source_header(rest, path, **kwargs)
    return with_single_source_header(content, path, **kwargs)


def kebab_slug(name: str) -> str:
    """Lowercase-kebab slug of a name (T18/T19): non-alphanumerics collapse
    to single dashes, edges stripped. Empty/only-punctuation input stays
    empty — callers fail loud on that."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def adr_target_path(profile: dict) -> str:
    """Per-profile path of the first ADR (T18): docs/decisions/ADR-0001-<slug>.md,
    slug from meta.name. Raises RenderError on a name with no slug — an
    unnamed ADR file would be a determinism and manifest hazard, not a
    default."""
    slug = kebab_slug(str((profile.get("meta") or {}).get("name", "")))
    if not slug:
        raise RenderError(
            "adr-template: из meta.name не извлёкся kebab-slug — "
            "задай имя репы латиницей/цифрами"
        )
    return f"docs/decisions/ADR-0001-{slug}.md"


def agent_skill_name(profile: dict, skill: str) -> str:
    """Agent Skills frontmatter name (T19): ``<repo-slug>-<skill>`` —
    lowercase kebab per the Agent Skills spec, length-capped. Raises
    RenderError naming the fix when the composed name breaks the spec: a
    skeleton the vendor tooling refuses to load is worse than a failed
    render."""
    slug = kebab_slug(str((profile.get("meta") or {}).get("name", "")))
    name = f"{slug}-{skill}"
    if len(name) > AGENT_SKILLS_NAME_LIMIT or not re.fullmatch(
        r"[a-z0-9]+(-[a-z0-9]+)*", name
    ):
        raise RenderError(
            f"on-demand-skills: имя скилла {name!r} не проходит Agent Skills "
            f"(lowercase-kebab, максимум {AGENT_SKILLS_NAME_LIMIT} символов) — "
            "задай meta.name короче и латиницей"
        )
    return name


def scaffold_readme_map(rendered: dict[str, str]) -> str | None:
    """Body of the single-source map: one line per generated target with a
    SINGLE_SOURCE entry (`path: источник (-> src)`). Covers the static
    RENDER_TARGETS entries and the static opt-in paths (vendor-shims,
    scoped rules, knowledge frames, harness snippets). Dynamic per-instance
    outputs (ADR,
    module AGENTS.md, on-demand skills) have no static map key — their
    «править профиль» provenance is the compact header itself. None when
    nothing is mapped (no map file then — empty map would be a
    content-free render).
    """
    covered = {path for path, _template in RENDER_TARGETS} | {
        path for path, _template, _vendor in OPTIONAL_TARGETS.values()
    } | set(SNIPPET_PATH.values())
    lines: list[str] = []
    for path in sorted(covered):
        if path not in rendered:
            continue
        entries = SINGLE_SOURCE.get(path)
        if not entries:
            continue
        sources = "; ".join(
            f"{what} (-> {where})" for what, where in entries
        )
        lines.append(f"{path}: {sources}")
    return "\n".join(lines) + "\n" if lines else None


def render_all(
    profile: dict,
    scan: dict,
    template_version: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Render every target file into memory. Returns {relative path: content}.

    Never writes to disk. ``extra`` carries analyzer facts the scan draft does
    not structure (existing doc summaries, contract doc rows, risk findings,
    preserved AGENTS.md sections); missing ``extra`` sections render as
    "not found".
    Every rendered file gets the single-source header (T25) inserted right
    after the contract-3 marker (:func:`header_for`); templates stay
    header-free — SINGLE_SOURCE in this module is the one source of truth.
    With ``docs_layout == "existing"`` the docs map (``docs/_index.md``) is
    not rendered at all; the omission is reported by :func:`render_skips`.
    Raises RenderError naming the template and missing variable when the
    profile lacks a field a template needs.
    """
    env = Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        undefined=StrictUndefined,
        autoescape=False,  # markdown output, not HTML
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.globals["scaffold_version"] = template_version
    apply_json_policy(env)

    ctx = _build_context(profile, scan, extra or {}, template_version)

    skipped_paths = {record["path"] for record in render_skips(profile)}
    rendered: dict[str, str] = {}
    for out_path, template_name in RENDER_TARGETS:
        if out_path in skipped_paths:
            continue
        try:
            rendered[out_path] = with_single_source_header(
                env.get_template(template_name).render(**ctx), out_path
            )
        except UndefinedError as exc:
            raise RenderError(
                f"{template_name} (would write {out_path}): "
                f"profile field missing or invalid: {exc.message}"
            ) from exc

    # Conduct IR (opt-in): rendered when the prose regulation renders — the
    # target covers both files. JSON has no comments, so the file carries no
    # single-source header: the `generated` key of the document is the
    # contract-3 marker itself (first key of the serialization). Hence no
    # with_single_source_header wrap, no SINGLE_SOURCE/GENERATED_PURPOSE
    # entry — the check-script precedent; the manifest recognises the file
    # by CONDUCT_IR_TEMPLATE and retire covers it.
    if ctx["conduct_rendered"]:
        try:
            rendered[CONDUCT_IR_NAME] = env.get_template(
                CONDUCT_IR_TEMPLATE
            ).render(**ctx)
        except UndefinedError as exc:
            raise RenderError(
                f"{CONDUCT_IR_TEMPLATE} (would write {CONDUCT_IR_NAME}): "
                f"profile field missing or invalid: {exc.message}"
            ) from exc

    # Opt-in targets (vendor-shims slice B, scoped rules T16): rendered only
    # when the target name appears in profile `targets` — human consent at
    # the gate. Vendor filenames (CLAUDE.md) may belong to hand-written
    # client files; scoped-rules paths belong to vendor tooling, but the
    # human still decides whether the client wants the translation at all.
    wanted = set(profile.get("targets") or [])
    skipped_target_names = {
        entry.get("target") for entry in profile.get("target_skips") or []
    }
    for target, (out_path, template_name, _vendor) in OPTIONAL_TARGETS.items():
        if target not in wanted or out_path in skipped_paths:
            continue
        try:
            rendered[out_path] = _with_header_after_frontmatter(
                env.get_template(template_name).render(**ctx), out_path
            )
        except UndefinedError as exc:
            raise RenderError(
                f"{template_name} (would write {out_path}): "
                f"profile field missing or invalid: {exc.message}"
            ) from exc

    # Knowledge layer (T18): adr-template — opt-in with a per-profile path
    # (slug from meta.name), so it lives outside the static OPTIONAL_TARGETS.
    # Same gate semantics: explicit "adr-template" in targets, target_skips
    # respected via skipped_paths (records land in render_skips).
    if "adr-template" in wanted and "adr-template" not in skipped_target_names:
        adr_path = adr_target_path(profile)
        if adr_path not in skipped_paths:
            try:
                rendered[adr_path] = with_single_source_header(
                    env.get_template(ADR_TEMPLATE).render(**ctx),
                    adr_path,
                    purpose=ADR_PURPOSE,
                    dont_write=(
                        ("системный контекст", ARCHITECTURE_MD_PATH),
                    ),
                )
            except UndefinedError as exc:
                raise RenderError(
                    f"{ADR_TEMPLATE} (would write {adr_path}): "
                    f"profile field missing or invalid: {exc.message}"
                ) from exc

    # On-demand skills (T19, opt-in): one skeleton per name in profile
    # `on_demand_skills`. Frontmatter must stay the first block (Agent
    # Skills parsers require `---` on line 1), so the marker+header land
    # right after the closing `---` — the T16 mechanism
    # (:func:`_with_header_after_frontmatter`).
    if (
        ON_DEMAND_SKILLS_TARGET in wanted
        and ON_DEMAND_SKILLS_TARGET not in skipped_target_names
    ):
        for skill in profile.get("on_demand_skills") or []:
            out_path = f"{SKILLS_DIR}/{skill}/SKILL.md"
            if out_path in skipped_paths:
                continue
            try:
                rendered[out_path] = _with_header_after_frontmatter(
                    env.get_template(SKILL_SKELETON_TEMPLATE).render(
                        **ctx,
                        skill_name=skill,
                        skill_full_name=agent_skill_name(profile, skill),
                    ),
                    out_path,
                    purpose=(
                        f"on-demand skill {skill}: procedure skeleton, "
                        "loaded only when the procedure is due"
                    ),
                    dont_write=(("агентские правила", AGENTS_MD_PATH),),
                )
            except UndefinedError as exc:
                raise RenderError(
                    f"{SKILL_SKELETON_TEMPLATE} (would write {out_path}): "
                    f"profile field missing or invalid: {exc.message}"
                ) from exc

    # Contracts map: explicit opt-in only (default = no second index).
    cm = (profile.get("conventions") or {}).get("contracts_map")
    if cm in ("generate", "pointer") and CONTRACTS_MAP_PATH not in skipped_paths:
        try:
            rendered[CONTRACTS_MAP_PATH] = with_single_source_header(
                env.get_template("contracts-map.j2").render(**ctx),
                CONTRACTS_MAP_PATH,
            )
        except UndefinedError as exc:
            raise RenderError(
                f"contracts-map.j2 (would write {CONTRACTS_MAP_PATH}): "
                f"profile field missing or invalid: {exc.message}"
            ) from exc

    # Nested per-module AGENTS.md: short subtree rule files (S-канон
    # «convergence on nested AGENTS.md»); per module with non-empty rules.
    if "module-agents" in wanted and "module-agents" not in skipped_target_names:
        for module in ctx["modules"]:
            module_path = str(module.get("path", "")).strip("/")
            rules = [str(r) for r in (module.get("rules") or []) if str(r).strip()]
            if not module_path or not rules:
                continue
            out_path = f"{module_path}/AGENTS.md"
            try:
                # Per-instance path (no stable key in the maps): header
                # pieces passed explicitly.
                rendered[out_path] = with_single_source_header(
                    env.get_template(MODULE_AGENTS_TEMPLATE).render(
                        **ctx, module=module
                    ),
                    out_path,
                    purpose=(
                        f"правила поддерева {module_path}/ "
                        "(уточняют корневой AGENTS.md)"
                    ),
                    dont_write=(("карту модулей", "ai/module-index.md"),),
                )
            except UndefinedError as exc:
                raise RenderError(
                    f"{MODULE_AGENTS_TEMPLATE} (would write {out_path}): "
                    f"profile field missing or invalid: {exc.message}"
                ) from exc

    # Per-runtime agent definition files (Task 10): dynamic paths, rendered
    # by generators.harness.render_harness from the same context (the
    # AGENTS.md `agent_files` lines above already name them). Under
    # `readiness: mvp` render_harness returns {} and render_skips carries
    # the directory pseudo-path record instead. Frontmatter must stay the
    # first block (vendor agent parsers require `---` on line 1), so the
    # marker+header land right after the closing `---` — the T16 mechanism
    # (:func:`_with_header_after_frontmatter`).
    try:
        harness_rendered = render_harness(env, ctx)
    except HarnessError as exc:
        # An out-of-enum role name (no role-body template) fails the render
        # loud with the one pipeline error type, not a raw TemplateNotFound.
        raise RenderError(str(exc)) from exc
    except UndefinedError as exc:
        raise RenderError(
            f"{HARNESS_AGENT_TEMPLATE}: profile field missing or invalid: "
            f"{exc.message}"
        ) from exc
    expected_agent_paths = {entry["path"]: entry for entry in agent_file_paths(profile)}
    if set(harness_rendered) != set(expected_agent_paths):
        # AGENTS.md «Роли»/agent_files already list the expected set; a
        # divergence (render_harness built its profile shape from ctx, this
        # set from the profile) must never silently drop an agent file.
        raise RenderError(
            "harness agents: расхождение набора файлов агентов — "
            f"render_harness вернул {sorted(harness_rendered)}, "
            f"agent_file_paths(profile) ожидает {sorted(expected_agent_paths)}; "
            "контекст рендера и профиль должны давать один и тот же набор"
        )
    for path, entry in expected_agent_paths.items():
        rendered[path] = _with_header_after_frontmatter(
            harness_rendered[path],
            path,
            purpose=f"сабагент {entry['role']}",
            dont_write=(("агентские правила", AGENTS_MD_PATH),),
        )

    # Per-runtime snippets (Task 11): ready-to-paste config fragments for
    # restrictions the runtime enforces only through its own config file —
    # the generator never writes that config, the human pastes the
    # fragments. render_snippets returns raw markdown (marker on line 1);
    # the wrap is the plain-markdown mechanism. Under readiness: mvp, and
    # for a harness with no applicable fragment, nothing renders (the MVP
    # skip record / the capability table cover the omission).
    # No HarnessError conversion here: render_snippets raises none — the
    # unsafe-zone path check (_deny_glob) runs earlier, in _build_context.
    try:
        snippets_rendered = render_snippets(env, ctx)
    except UndefinedError as exc:
        raise RenderError(
            f"{HARNESS_SNIPPET_TEMPLATE}: profile field missing or invalid: "
            f"{exc.message}"
        ) from exc
    for snippet_path, snippet_content in snippets_rendered.items():
        rendered[snippet_path] = with_single_source_header(
            snippet_content, snippet_path
        )

    # Single-source map (.scaffold/README.md, compact-frames change): the
    # «сюда НЕ писать» map moved out of the file bodies into one reference
    # file, rendered by the same pipeline (marker + one-line provenance +
    # manifest protection). Skipped (absent from output) when nothing in the
    # render is mapped — an empty map is not a generated file.
    scaffold_map_body = scaffold_readme_map(rendered)
    if scaffold_map_body is None and SCAFFOLD_README_NAME in rendered:
        # Defensive: never leave a stale map entry.
        rendered.pop(SCAFFOLD_README_NAME, None)
    if scaffold_map_body is not None:
        try:
            rendered[SCAFFOLD_README_NAME] = with_single_source_header(
                env.get_template("readme-map.j2").render(
                    **ctx, scaffold_map_body=scaffold_map_body
                ),
                SCAFFOLD_README_NAME,
            )
        except UndefinedError as exc:
            raise RenderError(
                f"readme-map.j2 (would write {SCAFFOLD_README_NAME}): "
                f"profile field missing or invalid: {exc.message}"
            ) from exc
    return rendered


# ── Context budget ───────────────────────────────────────────────────────────


def _top_sections(content: str, count: int = 3) -> list[tuple[str, int]]:
    """Top-N heaviest ``## `` sections of a markdown file: [(title, lines)].

    A section spans from its heading to the next one (or EOF); text before
    the first heading (marker, single-source header, intro) is not a section.
    A ``## `` line inside a code fence is still counted as a heading — the
    split is line-based on purpose: this is advisory statistics for the
    budget warning, not a markdown parser.
    """
    sections: list[tuple[str, int]] = []
    title: str | None = None
    lines = 0
    for line in content.splitlines():
        if line.startswith("## "):
            if title is not None:
                sections.append((title, lines))
            title, lines = line[3:].strip(), 0
        elif title is not None:
            lines += 1
    if title is not None:
        sections.append((title, lines))
    sections.sort(key=lambda item: item[1], reverse=True)
    return sections[:count]


def _agent_metadata_lines(content: str) -> int:
    """Lines of YAML front-matter strictly between the first ``---`` line
    and the next ``---`` line. Content without that shape counts as 0 —
    this is advisory accounting for the startup budget, not a parser."""
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        return 0
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return i - 1
    return 0


def _startup_budget(rendered: dict[str, str], profile: dict | None) -> dict:
    """Per-harness startup estimate: AGENTS.md lines plus the front-matter
    metadata lines of the harness's ``scaffold-*`` agents (what the harness
    loads into context at session start). Advisory like the rest of the
    budget: exceeded harnesses are named in ``startup_warning`` with the
    fix advice — never an error. No profile / no ``harnesses`` → empty
    ``startup``, no warning. Returns the extra dict keys only."""
    startup: dict[str, dict[str, int | bool]] = {}
    harnesses = (profile or {}).get("harnesses") or []
    if not harnesses:
        return {"startup": startup, "startup_warning": None}
    agents_lines = len((rendered.get(AGENTS_MD_PATH) or "").splitlines())
    over: list[tuple[str, int]] = []
    for harness in harnesses:
        lines = agents_lines
        agent_dir = AGENT_DIR.get(harness)
        if agent_dir is not None:
            agent_prefix = agent_dir + "/" + AGENT_PREFIX
            for path, content in rendered.items():
                if path.startswith(agent_prefix):
                    lines += _agent_metadata_lines(content)
        exceeded = lines > CONTEXT_LINES_LIMIT
        startup[harness] = {
            "lines": lines,
            "limit": CONTEXT_LINES_LIMIT,
            "exceeded": exceeded,
        }
        if exceeded:
            over.append((harness, lines))
    warning = None
    if over:
        detail = ", ".join(f"{harness} ({n} стр.)" for harness, n in over)
        warning = (
            f"Стартовый контекст (AGENTS.md + метаданные агентов "
            f"scaffold-*) превышает лимит {CONTEXT_LINES_LIMIT} стр. "
            f"на харнесах: {detail}. Совет: сократи description в "
            "front-matter агентов — метаданные агентов грузятся на "
            "старте сессии."
        )
    return {"startup": startup, "startup_warning": warning}


def measure_context_budget(rendered: dict[str, str], profile: dict | None = None) -> dict:
    """Context budget of the always-on file (T14): AGENTS.md only.

    Lines are counted exactly; tokens are the chars/4 heuristic (no
    tokenizer dependency). Advisory, never an error: over
    ``CONTEXT_LINES_LIMIT`` the returned dict carries ``exceeded: True``
    and a human-readable ``warning`` (totals, top-3 heaviest ``## ``
    sections, fix suggestion) for the run report. Files other than
    AGENTS.md are on-demand (Navigation pointers), so they are not
    budgeted. Pure read of the render output — never changes content.

    Process frames (review / evidence / task-card, opt-in) are separate:
    they are NOT always-on, but they are loaded on task start when opted
    in, so their combined size is reported as a per-run hint
    (``process_warning``) with its own limit — never a hard error, and
    never merged into the AGENTS.md budget.

    With ``profile`` given, a per-harness startup estimate is added
    (``startup`` / ``startup_warning``): AGENTS.md lines plus the
    front-matter metadata of the harness's ``scaffold-*`` agents — what
    the harness loads at session start. ``artifact_lines`` reports the
    line count of every rendered path. ``profile`` is optional so
    existing single-argument callers keep working.

    Interface note (brief point 5): a standalone function over the
    ``render_all`` output rather than a changed ``render_all`` return
    shape — every caller of ``render_all`` (manifest write/update, golden
    tests) keeps its ``{path: content}`` contract, and the orchestrator
    runs the measurement once on the final content (headers already
    prefixed).
    """
    empty = {
        "lines": 0,
        "tokens_estimate": 0,
        "limit": CONTEXT_LINES_LIMIT,
        "exceeded": False,
        "top_sections": [],
        "warning": None,
        "process_lines": 0,
        "process_tokens_estimate": 0,
        "process_limit": PROCESS_CONTEXT_LINES_LIMIT,
        "process_files": [],
        "process_warning": None,
        "startup": {},
        "startup_warning": None,
    }
    artifact_lines = {
        path: len(content.splitlines()) for path, content in rendered.items()
    }
    content = rendered.get(AGENTS_MD_PATH)
    if content is None:
        process = _process_frames_budget(rendered)
        startup = _startup_budget(rendered, profile)
        return {**empty, **process, **startup, "artifact_lines": artifact_lines}
    lines = len(content.splitlines())
    tokens_estimate = len(content) // CONTEXT_TOKENS_CHARS_PER_TOKEN
    top_sections = _top_sections(content)
    warning = None
    if lines > CONTEXT_LINES_LIMIT:
        tops = ", ".join(f"{title} ({n} стр.)" for title, n in top_sections)
        warning = (
            f"AGENTS.md превышает бюджет always-on контекста: "
            f"{lines} стр. (лимит {CONTEXT_LINES_LIMIT}), "
            f"~{tokens_estimate} токенов (оценка chars/{CONTEXT_TOKENS_CHARS_PER_TOKEN}). "
            f"Самые тяжёлые секции: {tops}. "
            "Совет: вынеси самые тяжёлые секции в on-demand файлы "
            "или отдельный скилл — always-on контекст должен оставаться коротким."
        )
    return {
        "lines": lines,
        "tokens_estimate": tokens_estimate,
        "limit": CONTEXT_LINES_LIMIT,
        "exceeded": lines > CONTEXT_LINES_LIMIT,
        "top_sections": top_sections,
        "warning": warning,
        **_process_frames_budget(rendered),
        **_startup_budget(rendered, profile),
        "artifact_lines": artifact_lines,
    }


def _process_frames_budget(rendered: dict[str, str]) -> dict:
    """Combined size hint for the opt-in process frames.

    Not a hard limit: the frames are loaded on task start only when opted
    in, so their total is advisory context cost, reported separately from
    the always-on AGENTS.md budget. Returns the extra dict keys only.
    """
    lines = 0
    files: list[str] = []
    content_lines: dict[str, int] = {}
    for path in PROCESS_FRAME_PATHS:
        content = rendered.get(path)
        if not content:
            continue
        n = len(content.splitlines())
        lines += n
        files.append(path)
        content_lines[path] = n
    if not files:
        return {
            "process_lines": 0,
            "process_tokens_estimate": 0,
            "process_limit": PROCESS_CONTEXT_LINES_LIMIT,
            "process_files": [],
            "process_warning": None,
        }
    warning = None
    if lines > PROCESS_CONTEXT_LINES_LIMIT:
        detail = ", ".join(f"{p} ({n} стр.)" for p, n in sorted(content_lines.items()))
        warning = (
            f"Процессные каркасы (опт-ин, грузятся на старте задачи при "
            f"включении) вместе занимают {lines} стр. (лимит "
            f"{PROCESS_CONTEXT_LINES_LIMIT}), ~{lines // CONTEXT_TOKENS_CHARS_PER_TOKEN} "
            f"токенов: {detail}. Совет: сократи факты в профиле — реестр "
            "evidence и регламент должны быть компактными; подробности — в "
            "on-demand файлы."
        )
    return {
        "process_lines": lines,
        "process_tokens_estimate": lines // CONTEXT_TOKENS_CHARS_PER_TOKEN,
        "process_limit": PROCESS_CONTEXT_LINES_LIMIT,
        "process_files": files,
        "process_warning": warning,
    }


def _review_has_content(profile: dict) -> bool:
    """True when the profile carries at least one review-relevant fact (a
    process/review/escalation/security section key that renders a section in
    review.j2). With none the frame would be a bare heading — the empty-data
    gate skips it (see render_skips)."""
    process = (profile.get("process") or {})
    review = (profile.get("review") or {})
    escalation = (profile.get("escalation") or {})
    security = (profile.get("security") or {})
    if any(
        (
            process.get("closure_first"),
            process.get("tdd_required"),
            process.get("claims_require_evidence"),
            process.get("parallel_writer"),
            process.get("statuses"),
            process.get("delegation_budget"),
        )
    ):
        return True
    if any(
        (
            review.get("levels"),
            review.get("independent"),
            review.get("stable_baseline"),
        )
    ):
        return True
    if escalation.get("channels") or escalation.get("rule"):
        return True
    if any(
        (
            security.get("default_access"),
            security.get("secrets_rule"),
            security.get("source_rule"),
        )
    ):
        return True
    return False


def render_skips(profile: dict) -> list[dict]:
    """Machine-readable skip records for targets render_all omits entirely.

    Each record is ``{"path": ..., "reason": ...}``; orchestration (SKILL.md
    step 6) includes the reasons verbatim in the run report. Sources, merged
    (same path = first reason wins): readiness mvp, docs_layout ==
    "existing" (the docs map belongs to the client's wiki), conventions
    contracts_map == "skip" (S-2: the client's map already indexes
    contracts), profile ``target_skips`` — per-target human skips with
    reasons, the workflow opt-in (T21: without "workflow" in targets the
    pipeline frame is not rendered), the scoped-rules empty-globs skip (T16:
    opted in but the profile has no modules and no forbidden zones).
    """
    by_path: dict[str, str] = {}
    if (profile.get("readiness") or "standard") == "mvp":
        for path, _template in RENDER_TARGETS:
            if path not in MVP_PATHS:
                by_path.setdefault(path, MVP_SKIP_REASON)
        by_path.setdefault(CONTRACTS_MAP_PATH, MVP_SKIP_REASON)
        # Conduct IR is not a RENDER_TARGETS entry (no single-source
        # header), so the loop above cannot see it — same treatment as the
        # contracts map: one mvp record per skipped file.
        by_path.setdefault(CONDUCT_IR_NAME, MVP_SKIP_REASON)
        if profile.get("harnesses"):
            # Harness outputs (agent files, snippets) are out of the MVP
            # set too: one directory pseudo-path record, same convention
            # as the ADR/on-demand-skips (trailing slash, not a file).
            by_path.setdefault(HARNESS_OUTPUTS_DIR, MVP_SKIP_REASON)
    if _docs_map_skipped(profile):
        by_path.setdefault(DOCS_MAP_PATH, DOCS_MAP_SKIP_REASON)
    conventions = profile.get("conventions") or {}
    cm = conventions.get("contracts_map")
    if cm == "skip":
        by_path.setdefault(
            CONTRACTS_MAP_PATH,
            "скипнуто: контракты уже индексирует карта документации клиента",
        )
    elif cm not in ("generate", "pointer"):
        by_path.setdefault(
            CONTRACTS_MAP_PATH,
            "не рендерится по умолчанию: задай conventions.contracts_map "
            "(generate | pointer | skip), если карта контрактов нужна",
        )
    for entry in profile.get("target_skips") or []:
        target = entry.get("target", "")
        reason = entry.get("reason", "skipped by human decision")
        paths = TARGET_PATHS.get(target, ())
        if target == "adr-template":
            # A human skip decision must never crash the render: with a
            # name that yields no slug there is no file path to name, so
            # the reason lands on the directory-pseudo-path (the same
            # convention as the empty-on_demand_skills record further
            # down: list-valued skips record under the list's directory).
            try:
                paths = (adr_target_path(profile),)
            except RenderError:
                paths = (f"{ADR_DIR}/",)
        elif target == ON_DEMAND_SKILLS_TARGET:
            paths = tuple(
                f"{SKILLS_DIR}/{name}/SKILL.md"
                for name in profile.get("on_demand_skills") or []
            )
        elif target == "module-agents":
            # Same shape the renderer writes: one AGENTS.md per module with
            # non-empty rules; a human skip covers exactly those files.
            paths = tuple(
                f"{str(m.get('path', '')).strip('/')}/AGENTS.md"
                for m in profile.get("modules") or []
                if str(m.get("path", "")).strip("/")
                and any(str(r).strip() for r in (m.get("rules") or []))
            )
        for path in paths:
            by_path.setdefault(path, reason)
    # Workflow scaffold (T21): opt-in — the pipeline is the client's own
    # process; process frames (T21 precedent) render only on an explicit
    # workflow target. Placed after target_skips so a human skip reason
    # (contradictory config) still wins the path.
    if "workflow" not in (profile.get("targets") or []):
        by_path.setdefault(
            "ai/workflow.md",
            "не рендерится по умолчанию: опт-ин — добавь workflow в targets, "
            "если каркас конвейера нужен",
        )
    # Process frames (adapter methodology overlay): review / evidence /
    # task-card are opt-in like workflow — the client's process policy is
    # theirs to adopt, never invented by the renderer. Without the opt-in
    # they are not rendered and report a skip record with the reason.
    # Review gains a second gate (empty-data rule): with the opt-in but with
    # no process/review/escalation/security facts in the profile the frame
    # would be a bare heading — the same «пусто → не рендерится» rule as
    # workflow/granularity. The concrete reason lands in the report.
    wanted_namespace = set(profile.get("targets") or [])
    if "review" not in wanted_namespace:
        by_path.setdefault(
            "ai/review.md",
            "не рендерится по умолчанию: опт-ин — добавь review в targets, "
            "если регламент разработки и ревью нужен",
        )
    elif not _review_has_content(profile):
        by_path.setdefault(
            "ai/review.md",
            "не рендерится: в профиле нет данных регламента "
            "(process/review/escalation/security) — заполни секции или "
            "убери review из targets",
        )
    for _target, _path, _reason in (
        ("evidence", "ai/evidence.md",
         "не рендерится по умолчанию: опт-ин — добавь evidence в targets, "
         "если реестр evidence нужен"),
        ("task-card", "docs/tasks/task-card.template.md",
         "не рендерится по умолчанию: опт-ин — добавь task-card в targets, "
         "если карточка контракта задачи нужна"),
    ):
        if _target not in wanted_namespace:
            by_path.setdefault(_path, _reason)
    # Orchestration contract (handoff mode): opt-in like the process frames —
    # the lead-only contour is the client's way of working, never a default.
    if "orchestration" not in wanted_namespace:
        by_path.setdefault(
            "ai/orchestration.md",
            "не рендерится по умолчанию: опт-ин — добавь orchestration в "
            "targets, если контракт оркестрации нужен",
        )
    # Conduct (opt-in): without the target neither the prose regulation nor
    # the IR renders — one shared skip record per file with the opt-in
    # reason (spec §12). With the target but without a usable task-card
    # (not opted in, or human-skipped) the write gate has no cards to read:
    # both files drop with the concrete reason. The loader rejects the
    # contradiction outright; a profile dict that bypasses the loader still
    # gets the honest record instead of a silent partial render. Placed
    # after target_skips and the mvp block, so a human reason and the mvp
    # reason win the path (setdefault).
    conduct_skipped_names = {
        entry.get("target") for entry in profile.get("target_skips") or []
    }
    if CONDUCT_TARGET not in wanted_namespace:
        by_path.setdefault(CONDUCT_MD_PATH, CONDUCT_SKIP_REASON)
        by_path.setdefault(CONDUCT_IR_NAME, CONDUCT_SKIP_REASON)
    elif (
        "task-card" not in wanted_namespace
        or "task-card" in conduct_skipped_names
    ):
        by_path.setdefault(CONDUCT_MD_PATH, CONDUCT_TASK_CARD_REASON)
        by_path.setdefault(CONDUCT_IR_NAME, CONDUCT_TASK_CARD_REASON)
    # Scoped rules (T16, opt-in): with no modules and no forbidden zones the
    # globs frontmatter would be empty — rendering a rule file that applies
    # nowhere (or worse, with a catch-all `**`) is worse than a skip record
    # naming the reason. Only recorded for targets the human opted into.
    wanted = set(profile.get("targets") or [])
    if not _scoped_glob_paths(profile):
        for target, path in (
            ("cursor-rules", CURSOR_RULES_PATH),
            ("copilot-instructions", COPILOT_INSTRUCTIONS_PATH),
        ):
            if target in wanted:
                by_path.setdefault(
                    path,
                    "скипнуто: нет модулей и forbidden zones — globs пусты, "
                    "правилу нечего скоупить",
                )
    # Knowledge layer (T18, opt-in): without the target name in `targets`
    # the frame is not rendered; a skip record explains the opt-in
    # (workflow precedent). Placed after target_skips so a human skip
    # reason (contradictory config) still wins the path. adr-template with
    # docs_layout == "existing": the client's docs root is not ours to
    # create directories in (T10 precedent — docs-map skip), so the frame
    # is deferred with a skip record instead. A name with no slug (and the
    # target not opted in) records nothing — there is no path to name;
    # an opted-in render fails loud in render_all instead, and an opted-in
    # skip record lands on the directory pseudo-path (branch below).
    try:
        adr_path: str | None = adr_target_path(profile)
    except RenderError:
        adr_path = None
    if adr_path is not None:
        _record_knowledge_skips(by_path, profile, wanted, conventions, adr_path)
    elif "adr-template" in wanted:
        # Opted in but the name yields no slug: the drop of the ADR link
        # from navigation must be visible, not a silent drop — record on the
        # directory pseudo-path instead of staying silent. setdefault: a
        # human target_skips reason (if any) still wins the path.
        by_path.setdefault(
            f"{ADR_DIR}/",
            "скипнуто: из meta.name не извлёкся kebab-slug — путь ADR "
            "не вывести; задай имя репы латиницей/цифрами",
        )
    # On-demand skills (T19): opted in but the profile names no skills —
    # a skip record beats a silent no-op (scoped-rules empty-globs
    # precedent). Without the opt-in: no record at all (claude-shim
    # semantics — the capability list is long, silence is the default).
    # Pseudo-path convention: list-valued skips record under the list's
    # directory (" dir/") — there is no single file to name; consumers
    # that resolve skip paths to files must skip directory-shaped records
    # (trailing slash).
    if ON_DEMAND_SKILLS_TARGET in wanted and not (
        profile.get("on_demand_skills") or []
    ):
        by_path.setdefault(
            f"{SKILLS_DIR}/",
            "скипнуто: on_demand_skills пуст — добавь имена скиллов в профиль",
        )
    return [{"path": path, "reason": reason} for path, reason in by_path.items()]


def _record_knowledge_skips(
    by_path: dict[str, str],
    profile: dict,
    wanted: set[str],
    conventions: dict,
    adr_path: str,
) -> None:
    """Skip records for the knowledge-layer opt-ins (T18), appended last so
    a human target_skips reason already in ``by_path`` wins (setdefault)."""
    for target, path in (
        ("architecture", ARCHITECTURE_MD_PATH),
        ("glossary", DOMAIN_MD_PATH),
        ("adr-template", adr_path),
    ):
        if target not in wanted:
            by_path.setdefault(
                path,
                f"не рендерится по умолчанию: опт-ин — добавь {target} в "
                "targets, если каркас нужен",
            )
        elif target == "adr-template" and conventions.get("docs_layout") == "existing":
            by_path.setdefault(
                adr_path,
                "скипнуто: docs-корень клиента существует (docs_layout: "
                "existing) — каталог решений не создаём в чужом docs",
            )


def _scoped_glob_paths(profile: dict) -> list[str]:
    """Scoped-rules glob sources (T16): module paths + forbidden-zone paths,
    profile order, deduplicated, normalized."""
    seen: list[str] = []
    candidates = [str(m.get("path", "")).strip("/") for m in profile.get("modules") or []]
    candidates += [str(z.get("path", "")).strip("/") for z in profile.get("forbidden_zones") or []]
    for path in candidates:
        if path and path not in seen:
            seen.append(path)
    return seen


def _docs_map_skipped(profile: dict) -> bool:
    return (profile.get("conventions") or {}).get("docs_layout") == "existing"


def _knowledge_nav_targets(profile: dict) -> list[tuple[str, str]]:
    """(path, purpose) for the knowledge-layer opt-ins (T18) that actually
    render — the Navigation section (AGENTS.md and the augment snippet)
    links created files only, never planned ones. The ADR purpose is the
    ADR_PURPOSE constant (per-profile path has no GENERATED_PURPOSE key).
    A name with no slug drops the ADR link instead of raising: an ADR
    whose path cannot be derived is never created (the render path fails
    loud in :func:`render_all`), and a link to a non-existent file would
    break the navigation check — navigation_snippet must stay usable for
    every valid profile (augment report, S-1).
    """
    wanted = set(profile.get("targets") or [])
    skipped = {rec["path"] for rec in render_skips(profile)}
    try:
        adr_path: str | None = adr_target_path(profile)
    except RenderError:
        adr_path = None
    out: list[tuple[str, str]] = []
    for target, path in (
        ("architecture", ARCHITECTURE_MD_PATH),
        ("glossary", DOMAIN_MD_PATH),
        ("adr-template", adr_path),
    ):
        if target in wanted and path is not None and path not in skipped:
            out.append((path, GENERATED_PURPOSE.get(path, ADR_PURPOSE)))
    return out


def _skill_nav_targets(profile: dict) -> list[dict]:
    """On-demand skill entries (T19) that actually render — for the AGENTS.md
    Skills section (T28) and the augment navigation snippet (fix round 1).
    Same gates :func:`render_all` applies to the
    skills pack — opt-in target present, no human target_skip, no per-path
    skip record — so only really-created files are linked, never planned
    ones (Navigation precedent, S-6; the render output itself is not yet
    available when the context is built, and the gate set is deterministic
    from the profile alone).
    """
    wanted = set(profile.get("targets") or [])
    skipped_names = {
        entry.get("target") for entry in profile.get("target_skips") or []
    }
    if (
        ON_DEMAND_SKILLS_TARGET not in wanted
        or ON_DEMAND_SKILLS_TARGET in skipped_names
    ):
        return []
    skipped = {rec["path"] for rec in render_skips(profile)}
    return [
        {"path": f"{SKILLS_DIR}/{skill}/SKILL.md", "name": skill}
        for skill in profile.get("on_demand_skills") or []
        if f"{SKILLS_DIR}/{skill}/SKILL.md" not in skipped
    ]


def navigation_snippet(profile: dict) -> str:
    """Pointers to the generated layer, for manual insertion (S-1): in
    augment mode the generated AGENTS.md is not written, so ai/* would be
    orphans. Deterministic from the profile alone — works whether or not
    AGENTS.md itself was rendered. Carries the same sections AGENTS.md
    would link: Navigation plus the Skills pointers when on-demand skills
    render (T28 fix round 1 — otherwise augment repos orphan the skill
    skeletons). Empty (no targets left) → ''.
    """
    skipped = {rec["path"] for rec in render_skips(profile)}
    lines = ["## Navigation", ""]
    for path, _template in RENDER_TARGETS:
        if path == AGENTS_MD_PATH or path in skipped:
            continue
        lines.append(f"- `{path}` — {GENERATED_PURPOSE[path]}.")
    for path, purpose in _knowledge_nav_targets(profile):
        lines.append(f"- `{path}` — {purpose}.")
    conventions = profile.get("conventions") or {}
    if conventions.get("docs_layout") == "existing":
        docs_map_path = conventions.get("docs_map_path") or ""
        if docs_map_path:
            lines.append(
                f"- `{docs_map_path}` — карта документации репы "
                "(существующая, не генерируется)."
            )
    skill_files = _skill_nav_targets(profile)
    if skill_files:
        # On-demand skills (T28 fix round 1): in augment mode the Skills
        # section of AGENTS.md is lost with the preserved hand-written
        # file — the snippet carries the same pointers (same gates as the
        # render, so linked files only), or the skeletons would be orphans
        # in augment repos.
        lines.append("")
        lines.append("## Skills")
        lines.append("")
        lines.append(
            "Процедуры живут в скиллах, а не в этом контексте: "
            "при релевантной задаче вызывай скилл по имени."
        )
        lines.append("")
        for skill in skill_files:
            lines.append(
                f"- `{skill['path']}` — скилл «{skill['name']}»: "
                "процедура; описание применения — в самом скилле."
            )
    if len(lines) <= 2:
        return ""
    return "\n".join(lines).rstrip() + "\n"


# ── Context shaping ──────────────────────────────────────────────────────────

# Second-level section headings of agents-md.j2 (quality.j2 include counted).
# A preserved section with the same title would shadow the generated section
# heading inside «Preserved», so its rendered title gets the audit suffix
# (read back suffix-free by preserved.read_preserved_sections). The literal
# " (preserved)" is duplicated in generators/preserved.py on purpose: that
# module stays importable without this one (see its header comment).
_AGENTS_MD_SECTION_TITLES = (
    "Session Start",
    "Commands",
    "Boundaries",
    "Preserved",
    "Роли",
    "Navigation",
    "Skills",
    "Definition of Done",
)
_PRESERVED_TITLE_SUFFIX = " (preserved)"

_INNER_HEADING_RE = re.compile(r"^(#{1,3})\s+(.*)$")


def _title_key(title: str) -> str:
    return " ".join(str(title).split()).casefold()


def _demote_inner_headings(content: str) -> str:
    """Demote `#`..`###` heading lines inside preserved content to `####`;
    deeper headings pass through, lines inside a fenced code block (``` or
    ~~~) stay verbatim. Keeps the Preserved subsection hierarchy intact —
    an inner heading must never terminate a `### ` subsection for the
    update audit (preserved.read_preserved_sections splits on level-3).
    Fence tracking is the shared code_fence_flags from preserved.py — the
    audit and the render must agree on what a fence is."""
    lines = content.splitlines()
    flags = code_fence_flags(lines)
    out: list[str] = []
    for line, in_fence in zip(lines, flags):
        if not in_fence:
            m = _INNER_HEADING_RE.match(line.strip())
            if m:
                line = "#### " + m.group(2).strip()
        out.append(line)
    return "\n".join(out)


def normalize_preserved(sections: Any) -> list[dict]:
    """Shape the orchestrator's ``extra["preserved"]`` handover for the
    agents-md template: blank-content sections are dropped («пусто → секция
    не выводится»), a title colliding with a template section heading
    renders with the ` (preserved)` suffix, title whitespace is collapsed
    (the audit compares titles whitespace-insensitively — the rendered
    heading must agree), inner `#`..`###` headings are demoted to `####`
    (outside code fences) and content is stripped — the template prints
    one blank line between sections."""
    normalized: list[dict] = []
    template_keys = {_title_key(t) for t in _AGENTS_MD_SECTION_TITLES}
    for section in sections or []:
        content = str(section.get("content") or "").strip()
        if not content:
            continue
        title = " ".join(str(section.get("title") or "").split())
        if _title_key(title) in template_keys:
            title += _PRESERVED_TITLE_SUFFIX
        normalized.append(
            {"title": title, "content": _demote_inner_headings(content)}
        )
    return normalized


def _build_context(
    profile: dict,
    scan: dict,
    extra: dict[str, Any],
    template_version: str = TEMPLATE_VERSION,
) -> dict[str, Any]:
    """Flatten profile/scan/extra into the fixed variable set templates use.

    Every variable a template references is defined here, so StrictUndefined
    fires only when the *profile* itself is missing required fields.
    ``template_version`` feeds the conduct IR's ``generated`` marker (the
    caller owns the version, same convention as ``render_all``).
    """
    forbidden = list(profile.get("forbidden_zones") or [])
    forbidden_norm = [str(z.get("path", "")).strip("/") for z in forbidden]

    # Scoped rules (T16): globs frontmatter from module paths + forbidden
    # zones, profile order, deduplicated (same source render_skips uses for
    # the empty-globs skip). Vendor tools match file globs, not directories,
    # so each path becomes `path/**` (subtree scope).
    scoped_globs = ", ".join(
        f"{path}/**" for path in _scoped_glob_paths(profile)
    )

    modules = []
    for module in profile.get("modules") or []:
        module_path = str(module.get("path", "")).strip("/")
        boundary = "-"
        for zone_norm, zone in zip(forbidden_norm, forbidden):
            if module_path == zone_norm or module_path.startswith(zone_norm + "/"):
                boundary = f"forbidden ({zone.get('rule', '')})"
        modules.append({**module, "boundary": boundary})

    # Navigation links only files that actually render (S-6/S-2: skip reasons
    # live in render_skips — one source of truth for what is omitted).
    skipped_nav = {rec["path"] for rec in render_skips(profile)}
    conventions_early = profile.get("conventions") or {}
    cm_rendered = conventions_early.get("contracts_map") in ("generate", "pointer")
    navigation = [
        {"path": path, "purpose": GENERATED_PURPOSE[path]}
        for path, template_name in RENDER_TARGETS
        if path != "AGENTS.md" and path not in skipped_nav
    ]
    if cm_rendered and CONTRACTS_MAP_PATH not in skipped_nav:
        navigation.append({
            "path": CONTRACTS_MAP_PATH,
            "purpose": GENERATED_PURPOSE[CONTRACTS_MAP_PATH],
        })
    # Knowledge layer (T18): opted-in frames are linked too — created files
    # only (skip records filtered inside the helper).
    for path, purpose in _knowledge_nav_targets(profile):
        navigation.append({"path": path, "purpose": purpose})

    # On-demand skills (T19 -> T28): the AGENTS.md Skills section links only
    # the skeletons that actually render (same gate set as the render).
    skill_files = _skill_nav_targets(profile)

    stack = profile.get("stack") or {}
    stack_line = (
        f"Language: {stack.get('language')};"
        f" packages via {stack.get('package_manager')}"
    )
    if stack.get("framework"):
        stack_line += f"; framework: {stack.get('framework')}"

    # Optional build/testing depth (T24): normalized here so the templates
    # test keys without StrictUndefined trips. Absent/empty keys render no
    # sections at all — not even headings (context budget, slice C).
    stack_config_raw = stack.get("config") or {}
    stack_config = {
        key: list(stack_config_raw.get(key) or [])
        for key in ("env", "secrets", "deploy")
    }
    testing_cfg = profile.get("testing") or {}
    testing_levels = [
        {
            "name": level.get("name", ""),
            "command": level.get("command", ""),
            "env": level.get("env") or "-",
            "covers": level.get("covers") or "-",
        }
        for level in testing_cfg.get("levels") or []
    ]
    testing_baseline = [
        {
            "test": item.get("test", ""),
            "command": item.get("command") or "",
            "environment": item.get("environment") or "",
            "cause": item.get("cause", ""),
            "workaround": item.get("workaround") or "",
            "status": item.get("status") or "",
        }
        for item in testing_cfg.get("baseline") or []
    ]

    conventions = profile.get("conventions") or {}

    # Orchestration (handoff mode): normalized defaults, never invented —
    # absent sections mean the generator defaults (single / 30 / sequential),
    # not silence in the template.
    orchestration_cfg = profile.get("orchestration") or {}
    orchestration_exec = orchestration_cfg.get("execution") or {}
    max_parallel_readers = orchestration_exec.get("max_parallel_readers")

    # Хардкоды в профиле (Task 5): vendor/stack-specific строки больше не
    # живут в шаблонах — только в профиле, и рендерятся только когда
    # непусты (T24 optionality: пусто → ни строки, ни заголовка).
    session_skills = [
        str(s).strip()
        for s in (profile.get("process") or {}).get("session_skills") or []
        if str(s).strip()
    ]
    stack_quality = [
        str(line).strip() for line in stack.get("quality") or [] if str(line).strip()
    ]
    arch_command = str((stack.get("commands") or {}).get("arch") or "").strip()
    # Snippet stop-hook commands (Task 11): the same commands AGENTS.md
    # renders, normalized to strings here so the snippet gate (render only
    # when both are non-empty) tests plain values, not StrictUndefined trips.
    stack_build = str((stack.get("commands") or {}).get("build") or "").strip()
    stack_test = str((stack.get("commands") or {}).get("test") or "").strip()

    # Machine-enforceable deny zones (Task 11): only zones the profile marks
    # machine_deny become snippet fragments. Normalization is the single
    # _deny_glob; an unsafe path (absolute, empty, ..-segment) fails the
    # whole render loud — RenderError naming the path, before any file is
    # rendered — a deny rule that does not match what the profile means is
    # worse than a failed run.
    deny_zones: list[str] = []
    for zone in forbidden:
        if not zone.get("machine_deny"):
            continue
        try:
            deny_zones.append(_deny_glob(str(zone.get("path", ""))))
        except HarnessError as exc:
            raise RenderError(str(exc)) from exc
    code_navigation = str(conventions.get("code_navigation") or "").strip()
    docs_tooling = [
        str(line).strip()
        for line in conventions.get("docs_tooling") or []
        if str(line).strip()
    ]

    # Фиксация результата (T29): optional conventions normalized here so the
    # workflow template tests keys without StrictUndefined trips; absent or
    # empty keys render no section at all — not even the heading (T24
    # precedent). Content only from the profile — no default conventions
    # are invented.
    commit_style = str(conventions.get("commit_style") or "")
    artifact_policy = [
        str(rule)
        for rule in conventions.get("artifact_policy") or []
        if str(rule).strip()
    ]

    # Granularity/workflow owner data (T31): optional profile sections
    # normalized like testing_levels — absent/empty keys keep the template
    # on the empty-scaffold branch; optional cells without a value render
    # as "-" (testing.levels precedent), never invented content.
    granularity_levels = [
        {
            "name": level.get("name", ""),
            "size": level.get("size") or "-",
            "unit": level.get("unit") or "-",
            "files": level.get("files") or "-",
            "ac": level.get("ac") or "-",
            "gate": level.get("gate") or "-",
            "artifact": level.get("artifact") or "-",
        }
        for level in (profile.get("granularity") or {}).get("levels") or []
    ]
    workflow_cfg = profile.get("workflow") or {}
    workflow_stages = [
        {
            "name": stage.get("name", ""),
            "skill": stage.get("skill") or "-",
            "artifact": stage.get("artifact") or "-",
            "skip_when": stage.get("skip_when") or "-",
        }
        for stage in workflow_cfg.get("stages") or []
    ]
    workflow_lifecycle = [
        str(line) for line in workflow_cfg.get("lifecycle") or [] if str(line).strip()
    ]

    # Existing docs map (ISSUES #4): when docs_layout == "existing", the scan
    # records the client's map path here; Navigation links to it instead of
    # leaving the repo's main docs entry unlinked. Empty = scan found no map,
    # Navigation then omits the link (no guessing paths).
    docs_map_path = conventions.get("docs_map_path") or ""

    scan_contracts_dir = next(
        (
            entry
            for entry in (scan.get("conventions") or [])
            if entry.get("kind") == "contracts-dir"
        ),
        None,
    )

    # Contract status has exactly one honest default (ISSUES S-5): the scan
    # lists only docs that exist on disk, so "present" is a fact; anything
    # richer must come from the human at the gate, not be invented.
    contracts = [
        {**contract, "status": contract.get("status") or "present"}
        for contract in (extra.get("contracts") or [])
    ]

    # Machine-contract inventory (slice E): the skill runs the analyzer
    # (discover) and passes extra["contracts_inventory"] — the renderer never
    # discovers anything itself. None/absent -> no section at all; [] -> the
    # section renders with an honest contract_not_found. path/detail/
    # diagnostics originate in repo files (paths, titles, ref strings) and
    # are untrusted: they are escaped and bounded before they touch the
    # markdown table (same treatment as every other repo-sourced cell).
    contracts_inventory = extra.get("contracts_inventory")
    if contracts_inventory is not None:
        contracts_inventory = [
            {
                **entry,
                "path": _path_cell(str(entry.get("path") or "")),
                "detail": _md_cell(str(entry.get("detail") or "")),
                "diagnostics": _diagnostics_cell(entry.get("diagnostics") or []),
            }
            for entry in contracts_inventory
        ]

    # Risks source of truth is the profile (ISSUES S-3): update re-renders
    # them deterministically, manual edits to ai/risks.md would conflict on
    # every update. extra.findings seed the profile at the init gate.
    # Optional fields normalized here so the template groups safely by
    # `area` (default section for omitted) and can test title/review_when
    # without StrictUndefined trips; schema keeps them optional for old
    # profiles (soft migration — the file, not the profile, is rewritten).
    profile_risks = list(profile.get("risks") or [])
    if not profile_risks:
        _validate_findings(list(extra.get("findings") or []))
    risks = [
        {
            **risk,
            "area": risk.get("area") or "Прочее",
            "title": risk.get("title") or "",
            "review_when": risk.get("review_when") or "",
        }
        for risk in profile_risks or list(extra.get("findings") or [])
    ]

    # Conduct (opt-in): the IR is built once here so both the prose
    # regulation and the runtime document read the same data — the
    # templates recompute nothing. ``deny_zones`` above are exactly the
    # already-normalized profile zone paths ``build_ir`` expects. The gate
    # is the brief's definition: target on, not skipped (the task-card
    # contradiction lands a skip record), not readiness mvp. An unknown
    # ``conduct.ask`` action fails the render loud at the profile gate.
    conduct_rendered = (
        conduct_active(profile)
        and (profile.get("readiness") or "standard") != "mvp"
        and CONDUCT_MD_PATH not in skipped_nav
    )
    conduct_ir: dict | None = None
    if conduct_rendered:
        try:
            conduct_ir = build_ir(profile, deny_zones, version=template_version)
        except ConductError as exc:
            raise RenderError(str(exc)) from exc

    return {
        "meta": profile.get("meta") or {},
        "stack": stack,
        "stack_line": stack_line,
        "modules": modules,
        "forbidden_zones": forbidden,
        "scoped_globs": scoped_globs,
        "skip": list(profile.get("skip") or []),
        "conventions": conventions,
        "docs_layout": conventions.get("docs_layout"),
        "docs_map_path": docs_map_path,
        "commit_style": commit_style,
        "artifact_policy": artifact_policy,
        "granularity_levels": granularity_levels,
        "workflow_stages": workflow_stages,
        "workflow_lifecycle": workflow_lifecycle,
        # T33: risks.md references the workflow lifecycle section only when
        # workflow.md is really part of this render — a §-reference to a file
        # outside the render output would be dangling.
        "workflow_rendered": any(
            entry["path"] == "ai/workflow.md" for entry in navigation
        ),
        # Orchestration (handoff mode, Task 7): mode and execution defaults
        # normalized here so the templates test them without StrictUndefined
        # trips; orchestration_rendered gates the AGENTS.md pointer — a link
        # to a skipped file would dangle (readiness: mvp case). agent_files
        # (Task 10) comes from the single source of agent paths
        # (generators.harness.agent_file_paths) — computed from the profile,
        # not from rendering, so AGENTS.md can list the files it precedes.
        "orchestration_mode": str(orchestration_cfg.get("mode") or "single"),
        "summary_lines": int(orchestration_cfg.get("summary_lines") or 30),
        "execution_writers": str(orchestration_exec.get("writers") or "sequential"),
        "max_parallel_readers": (
            int(max_parallel_readers) if max_parallel_readers else None
        ),
        # Task 10: harness agent files. orchestration_roles / role_models /
        # readiness are normalized here too — render_harness reads exactly
        # these keys, and the normalization must agree with agent_file_paths.
        "harnesses": list(profile.get("harnesses") or []),
        "orchestration_roles": harness_orchestration_roles(profile),
        "role_models": dict(orchestration_cfg.get("models") or {}),
        "readiness": profile.get("readiness") or "standard",
        "agent_files": agent_file_paths(profile),
        "orchestration_rendered": any(
            entry["path"] == "ai/orchestration.md" for entry in navigation
        ),
        # Conduct (opt-in): conduct.j2 renders the regulation from the IR
        # document plus these flags for its links section — the review /
        # evidence frames are conditionally rendered (opt-in + data gate),
        # so a link to a skipped file would dangle.
        "conduct_active": conduct_active(profile),
        "conduct_rendered": conduct_rendered,
        "conduct_ir": conduct_ir,
        "review_rendered": any(
            entry["path"] == "ai/review.md" for entry in navigation
        ),
        "evidence_rendered": any(
            entry["path"] == "ai/evidence.md" for entry in navigation
        ),
        "generated_files": navigation,
        "skill_files": skill_files,
        # Хардкоды в профиле (Task 5): session-start skills, quality lines,
        # arch-boundary command, code navigation, docs tooling — рендерятся
        # шаблонами только при непустом значении.
        "session_skills": session_skills,
        "stack_quality": stack_quality,
        "arch_command": arch_command,
        # Task 11 (snippets): machine_deny zone paths normalized by
        # _deny_glob (profile order) and the build/test commands the stop
        # hook chains; render_snippets reads exactly these keys.
        "deny_zones": deny_zones,
        "stack_build": stack_build,
        "stack_test": stack_test,
        "code_navigation": code_navigation,
        "docs_tooling": docs_tooling,
        # Analyzer facts beyond the profile (all default to "nothing found").
        "existing_docs": list(extra.get("existing_docs") or []),
        # Adopt-mode redirects (contract 4): old path -> new path lines in
        # the rendered docs map.
        "doc_redirects": list(extra.get("doc_redirects") or []),
        # Handover (ISSUES #5): non-inferable sections of a hand-written
        # AGENTS.md the human decided to keep, verbatim from the interview.
        # Normalized for the template (v0.3.0): empty sections dropped,
        # colliding titles suffixed, inner headings demoted below the
        # subsection level, content trimmed.
        "preserved": normalize_preserved(extra.get("preserved")),
        "contracts": contracts,
        "risks": risks,
        "owners": list(profile.get("owners") or []),
        "contracts_map_mode": conventions.get("contracts_map") or "generate",
        "stack_config": stack_config,
        "testing_levels": testing_levels,
        "testing_baseline": testing_baseline,
        # Raw scan evidence used for a provenance note in contracts-map.
        "scan_contracts_dir": scan_contracts_dir,
        # Slice E: machine-contract inventory (None -> no section, [] ->
        # contract_not_found) plus the analyzer version for provenance.
        "contracts_inventory": contracts_inventory,
        "contracts_analyzer_version": CONTRACTS_ANALYZER_VERSION,
        # Процессные каркасы (адаптация универсального регламента): только
        # non-inferable факты из профиля; каждый флаг/секция отсутствует или
        # пуст — соответствующий блок не рендерится (T24 optionality).
        "process_closure_first": bool((profile.get("process") or {}).get("closure_first")),
        "process_tdd_required": bool((profile.get("process") or {}).get("tdd_required")),
        "process_claims_require_evidence": bool(
            (profile.get("process") or {}).get("claims_require_evidence")
        ),
        "process_parallel_writer": bool((profile.get("process") or {}).get("parallel_writer")),
        "process_statuses": [
            str(s).strip()
            for s in (profile.get("process") or {}).get("statuses") or []
            if str(s).strip()
        ],
        "process_delegation_budget": str(
            (profile.get("process") or {}).get("delegation_budget") or ""
        ),
        "review_levels": [
            {
                "name": level.get("name", ""),
                "applies": level.get("applies") or "",
                "composition": level.get("composition") or "",
            }
            for level in (profile.get("review") or {}).get("levels") or []
        ],
        "review_independent": bool((profile.get("review") or {}).get("independent")),
        "review_stable_baseline": bool(
            (profile.get("review") or {}).get("stable_baseline")
        ),
        "evidence_claims": [
            {
                "claim_id": claim.get("claim_id", ""),
                "input_version": claim.get("input_version") or "",
                "check": claim.get("check") or "",
                "expected": claim.get("expected") or "",
                "actual": claim.get("actual") or "",
                "exit_code": claim.get("exit_code") or "",
                "log_path": claim.get("log_path") or "",
                "status": claim.get("status") or "",
            }
            for claim in (profile.get("evidence") or {}).get("claims") or []
        ],
        "evidence_handoff": dict((profile.get("evidence") or {}).get("handoff") or {}),
        "escalation_channels": [
            str(c).strip()
            for c in (profile.get("escalation") or {}).get("channels") or []
            if str(c).strip()
        ],
        "escalation_rule": str((profile.get("escalation") or {}).get("rule") or ""),
        "security_default_access": str(
            (profile.get("security") or {}).get("default_access") or ""
        ),
        "security_secrets_rule": str(
            (profile.get("security") or {}).get("secrets_rule") or ""
        ),
        "security_source_rule": str(
            (profile.get("security") or {}).get("source_rule") or ""
        ),
    }
