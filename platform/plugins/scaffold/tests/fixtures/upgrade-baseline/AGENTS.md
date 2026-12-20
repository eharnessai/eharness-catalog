<!-- scaffold: generated v0.1.0 from agents-md.j2; ручные правки обнаруживаются на update -->
<!-- single-source: этот файл — источник по this file: session start, commands, boundaries, navigation, definition of done;
     сюда НЕ писать: карту модулей (-> ai/module-index.md); карту документации (-> docs/_index.md); реестр рисков (-> ai/risks.md); декомпозицию задач (-> ai/granularity.md); конвейер (-> ai/workflow.md) -->
# minimal-client — agent rules

Only facts that cannot be inferred from the code live here. Generated
reference files are linked under Navigation; do not restate repo structure
in this file.

## Session Start

Работать из корня git-репозитория. Перед любыми изменениями:

```bash
pwd
git rev-parse --show-toplevel
git status --short --branch
```

Порядок чтения: `ai/module-index.md` → профильные файлы `ai/` → ближайший
вложенный `AGENTS.md` (если есть).

- Первое действие в сессии — вызвать скилл `superpowers:using-superpowers`;
  подходящий процесс-скилл вызывать до любого ответа или действия (включая
  уточняющие вопросы) — процесс первее имплементации.
- Правки только в рамках задачи; файлы вне карты модулей — с явного
  подтверждения.
- Чужие незакоммиченные изменения молча не откатывать.
- Коммит и push — только если указаны в задаче или согласованном плане;
  в основную ветку — никогда.

## Commands

| Action | Command |
|---|---|
| build | `go build ./...` |
| test | `go test ./...` |
| lint | `go vet ./...` |

Language: go; packages via go modules.

## Boundaries

- `vendor` — do-not-edit.

Generated files (`ai/`, `docs/_index.md`) belong to the scaffold: hand edits
to them are detected and will conflict on the next update.

## Navigation

- `ai/module-index.md` — module map: paths, kinds, descriptions, boundaries.
- `docs/_index.md` — documentation map: what to read when, redirects.
- `ai/risks.md` — known risks: intake -> thematic sections, triad where / consequence / check.
- `ai/owners.md` — owners and approval points: area, owner, where to agree.
- `ai/build.md` — build/lint/generation commands and generated-code policy.
- `ai/testing.md` — test taxonomy: minimal relevant checks, full-run policy.
- `ai/granularity.md` — task granularity: decomposition levels, size thresholds, agent handoff.
- `ai/workflow.md` — workflow pipeline: stages, artifacts, skip rules, artifact lifecycle.
- `ai/review.md` — process and review: closure, TDD, levels, statuses, delegation, security.
- `ai/evidence.md` — evidence registry: claims, input version, handoff; a-proto claims honest statuses.
- `docs/tasks/task-card.template.md` — task contract card: goal, scope, acceptance; filled per task, not inferred.

## Definition of Done

- `go build ./...` and `go test ./...` pass.
- `go vet ./...` passes.
- `gofmt` applied; `go vet ./...` and `go test -race ./...` clean.
- Integration tests stay behind an env marker (e.g. `INTEGRATION=1`) and do
  not run in the default `go test ./...` pass.
- Scaffold refreshed via scaffold update when modules or docs layout
  changed.
