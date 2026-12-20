<!-- scaffold: generated v0.1.0 from docs-map.j2; ручные правки обнаруживаются на update -->
<!-- single-source: этот файл — источник по documentation map: what to read when, redirects;
     сюда НЕ писать: карту модулей (-> ai/module-index.md); команды сборки и генерации (-> ai/build.md) -->
# Documentation map — minimal-client

Layout: recommended structure; existing docs move into it (git keeps their
history), old paths get a redirect row.

| File | What it covers | Old path |
|---|---|---|
| _none registered for the move yet_ | | |

## Generated scaffold files

| File | What it covers | When to read |
|---|---|---|
| `ai/module-index.md` | module map: paths, kinds, descriptions, boundaries | before working in the matching area |
| `docs/_index.md` | documentation map: what to read when, redirects | before working in the matching area |
| `ai/risks.md` | known risks: intake -> thematic sections, triad where / consequence / check | before working in the matching area |
| `ai/owners.md` | owners and approval points: area, owner, where to agree | before working in the matching area |
| `ai/build.md` | build/lint/generation commands and generated-code policy | before working in the matching area |
| `ai/testing.md` | test taxonomy: minimal relevant checks, full-run policy | before working in the matching area |
| `ai/granularity.md` | task granularity: decomposition levels, size thresholds, agent handoff | before working in the matching area |
| `ai/workflow.md` | workflow pipeline: stages, artifacts, skip rules, artifact lifecycle | before working in the matching area |
| `ai/review.md` | process and review: closure, TDD, levels, statuses, delegation, security | before working in the matching area |
| `ai/evidence.md` | evidence registry: claims, input version, handoff; a-proto claims honest statuses | before working in the matching area |
| `docs/tasks/task-card.template.md` | task contract card: goal, scope, acceptance; filled per task, not inferred | before working in the matching area |

## Как вести документацию

Структура — Diátaxis (how-to / reference / concept / decision): при
рефакторинге и создании документации используйте скилл `docs-diataxis` —
он решает, что и куда класть, дубли и пересказ статуса — мимо.
Паблиш по умолчанию — mkdocs, если в репе нет другого конвейера документации.
