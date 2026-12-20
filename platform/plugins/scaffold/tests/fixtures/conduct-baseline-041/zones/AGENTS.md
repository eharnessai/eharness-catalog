<!-- scaffold: generated v0.4.1 from agents-md.j2; ручные правки обнаруживаются на update -->
<!-- single-source: править профиль (.scaffold/scaffold.profile.yaml) -->
# minimal-client — agent rules

## Session Start

Работать из корня git-репозитория. Перед любыми изменениями:

```bash
pwd
git rev-parse --show-toplevel
git status --short --branch
```

Порядок чтения — по необходимости: `ai/module-index.md`, когда задача пересекает
границы модулей; файлы `ai/` — по колонке «когда читать» в Navigation; ближайший
вложенный `AGENTS.md` — при работе в его поддереве.

- Правки только в рамках задачи; файлы вне карты модулей — с явного
  подтверждения.
- Чужие незакоммиченные изменения молча не откатывать.
- Коммит и push — только если указаны в задаче или согласованном плане;
  в основную ветку — никогда.

## Commands

| Action | Command |
|---|---|
| build | `python3 --version` |
| test | `make test` |
| lint | `python3 -m py_compile svc/api/main.py` |

Language: go; packages via go modules.

## Boundaries

- `vendor` — do-not-edit.

Generated files (`ai/`, `docs/_index.md`) belong to the scaffold: hand edits
to them are detected and will conflict on the next update.

## Navigation

- `ai/module-index.md` — module map: paths, kinds, boundaries.
- `docs/_index.md` — documentation map: what to read when, redirects.
- `ai/risks.md` — known risks: intake -> thematic sections, triad where / consequence / check.
- `ai/owners.md` — owners and approval points: area, owner, where to agree.
- `ai/build.md` — build/lint/generation commands and generated-code policy.
- `ai/testing.md` — test taxonomy: minimal relevant checks, full-run policy.
- `ai/granularity.md` — task granularity: decomposition levels, size thresholds, agent handoff.
- `ai/workflow.md` — workflow pipeline: stages, artifacts, skip rules, artifact lifecycle.
- `ai/evidence.md` — evidence registry: claims, input version, handoff; a-proto claims honest statuses.
- `docs/tasks/task-card.template.md` — task contract card: goal, scope, acceptance; filled per task, not inferred.

## Definition of Done

- `python3 --version` and `make test` pass.
- `python3 -m py_compile svc/api/main.py` passes.
- Scaffold refreshed via scaffold update when modules or docs layout
  changed.
