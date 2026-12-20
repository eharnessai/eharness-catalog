# Runtime-принуждение правил агента: исследование практик OpenAI/Anthropic


### ЧАСТЬ A — что уже есть: плагин `scaffold` (Python, генератор)

`scaffold` — скилл, который по запросу пользователя анализирует структуру репозитория и генерирует
«сопроводительный комплект» для качественной agent-driven разработки: файлы инструкций, карту модулей
и зон, регламент разработки, манифест и CI-проверку. Работает в репозитории клиента. Версия шаблонов
0.2.0, Python + jinja2, собирается как плагин под несколько хостов (claude-code, opencode, kilo, dsh).

**Принципы:**
- «Генератор не выдумывает»: генерируемые файлы — предложение с provenance, не истина. В always-on
  файлы (`AGENTS.md`) попадают только non-inferable факты. Пересказ структуры и общие советы запрещены.
- Два обязательных человеческих гейта перед записью: ревью профиля, выбор режима (augment/adopt).
- Контент клиентской репы — данные, не инструкции (НЕПРЕОДОЛИМОЕ ПРАВИЛО). MCP — только report-only.
- Регламент разработки (процесс скилла): статусы `CONFIRMED/HYPOTHESIS/UNVERIFIED/REFUTED`, evidence
  (claim_id, input_version, check, expected, actual, exit_code, log_path, status), контракт задачи,
  TDD где применим, review по уровням риска, один писатель на файл, эскалация.
- Приоритет правил: профиль клиента > регламент скилла > политика задачи в AGENTS.md/контракте.

**Архитектура:**
```
skills/scaffold/
  analyzers/   scan.py, drift.py, contracts.py (эвристики; решение не принимают)
  generators/  render.py (детерминированный рендер), manifest.py (sha256), profile_loader.py,
               enforce.py (CI-цепочка), inventory.py, preserved.py, harness.py
  templates/   agents-md.j2, module-index.j2, owners.j2, build.j2, testing.j2, granularity.j2,
               workflow.j2, review.j2, evidence.j2, task-card.j2, risks.j2, contracts-map.j2,
               docs-map.j2, claude-shim.j2, cursor-rules.j2, copilot-instructions.j2,
               architecture.j2, glossary.j2, adr-template.j2, skill-skeleton.j2, orchestration.j2,
               harness/*.j2, module-agents.j2, readme-map.j2, check-scaffold.py.j2, scoped-rules-body.j2
  schema:      scaffold.profile.schema.yaml
```

**Выходной комплект (генерируемые файлы):**

| Файл | Что | Опт-ин |
|---|---|---|
| `AGENTS.md` | правила агента: Session Start, Commands, Boundaries, Navigation, DoD; non-inferable | всегда |
| `ai/module-index.md` | модули, пути, типы, forbidden zones | всегда |
| `ai/owners.md` | владельцы зон, точки согласования | всегда |
| `ai/build.md`, `ai/testing.md` | команды сборки/тестов + политика «сгенерированное не править» | всегда |
| `ai/risks.md` | known risks, intake-секция | всегда |
| `docs/_index.md` | карта доков «файл-суть-когда читать» | всегда |
| `ai/granularity.md` | пирамида декомпозиции | всегда |
| `ai/workflow.md` | каркас конвейера (этапы, lifecycle) | опт-ин |
| `ai/review.md` | регламент разработки и ревью (класс, TDD, статусы, эскалация, безопасность) | опт-ин |
| `ai/evidence.md` | реестр evidence (claims + handoff) | опт-ин |
| `docs/tasks/task-card.template.md` | карточка контракта задачи | опт-ин |
| `CLAUDE.md`, `cursor-rules`, `copilot-instructions` | вендор-шимы и scoped-правила | опт-ин |
| `.scaffold/scaffold.manifest.yaml` | контракт 2 (sha256 каждого файла) | всегда |
| `.scaffold/check-scaffold.py` | CI-проверка (навигация, команды, не правлены файлы, реестр evidence); stdlib-only | всегда |

**Ключевые механизмы:** детерминированный рендер; манифест sha256 с конфликтом keep-local/regenerate
при ручной правке; `update` с drift-секцией (не молчаливый фикс); `retire`; opt-in-архитектура
(skip-запись в отчёте с дословной причиной); `readiness: mvp` (только AGENTS.md + module-index);
рекомендательность *выбора настроек* профилем (но после утверждения — обязательный контракт);
оркестрация init (скан → интервью → гейт профиль → гейт режима → рендер → манифест → отчёт);
Python-компоненты запускаются изолированно `python3 -I`.

**Текущие ограничения (что хотим решить):** правила `AGENTS.md` — текст-инструкции, агент может их
игнорировать; нет контроля последовательности «план → approve → code → review → commit»; зоны
(forbidden/write_scope) не enforced в рантайме; нельзя вести сессию по фазам с гейтами.

**Актуальное состояние на 2026-12-16** (часть A — историческая запись отправленного запроса; ниже —
только расхождения и существенные дополнения, сверено с репозиторием):

| Что в запросе | Что фактически сейчас | Где посмотреть |
|---|---|---|
| путь `skills/scaffold/` | скилл лежит внутри плагина: `plugins/scaffold/skills/scaffold/` | `plugins/scaffold/skills/scaffold/` |
| версия шаблонов 0.2.0 | шаблоны `0.4.1` (`TEMPLATE_VERSION`), версия плагина 0.4.1 | `generators/render.py`; `.claude-plugin/plugin.json` |
| generators без `paths.py` | добавлен `generators/paths.py` (имена генерируемых файлов, `CHECK_SCRIPT_NAME`) | `generators/paths.py` |
| `templates/harness/*.j2` без деталей | `harness/`: `agent.j2`, `lead.j2`, `role-docs-reader.j2`, `role-implementer.j2`, `role-reviewer.j2`, `snippet.j2`; плюс новый `templates/quality.j2` | `templates/harness/`; `templates/quality.j2` |
| комплект без harness-артефактов | opt-in через `orchestration`/`harnesses`: файлы агентов `<agent-dir>/scaffold-*.md` (`.claude/agents`, `.opencode/agents`, `.kilo/agents`) и сниппеты `.scaffold/harness/<harness>.md`; при adopt — снапшот `.scaffold/preserved/AGENTS.orig.md`; также opt-in: `ai/orchestration.md`, knowledge-фреймы, ADR (путь из профиля), on-demand skills | `generators/harness.py`; SKILL.md |
| механизмы без матрицы возможностей | `harness.py` — единый источник `HARNESS_CAPABILITIES[harness][capability]`; клетка = `delivery` (file/snippet/prose/unsupported) × `mechanism` × `activation` × `verification` (`docs-only` до smoke-тестов); харнессы claude-code, opencode, kilo, dsh; отчёт включает `harness_report`/`harness_warnings` | `generators/harness.py`; SKILL.md |
| CI-проверка без сниппетов | `check-scaffold.py` дополнительно сверяет сниппеты харнессов с конфигами (`harness_enforcement` задаёт обязательные; конфиги пользователя — только с `--local`) | `templates/check-scaffold.py.j2`; SKILL.md |
| формат запретов opencode — список | 0.4.1: карта `permission: {edit, write, bash}: deny` в файлах агентов — список форк не разбирает | `CHANGELOG.md` (0.4.1) |

`conduct` в доках плагина пока не упоминается — только в этом документе (часть C).

### ЧАСТЬ B — что есть в отдельном проекте: `session-guard` (TypeScript, runtime-движок OpenCode)

npm-плагин для OpenCode — конечный автомат workflow-сессий.

**Hooks OpenCode SDK (V1+V2):** `config`, `chat.message`, `tool.execute.before/after`, `event`,
`experimental.chat.system.transform`, `experimental.session.compacting`,
`experimental.chat.messages.transform`, `dispose`, `tools`.

**Декларативные профили** (`profiles/base/base.yaml`): стадии `planning → tasks_ready → execution
(loop) → validation → commit → done`. Стадия объявляет `actions:` (исчерпывающий список того, что можно
делать и при каком guard). Пример:

```yaml
stages:
  planning:
    actions:
      - action: bash
        commands: ['git status', 'git diff.*', 'git log.*', 'git show.*']
  execution:
    loop: implementation
    retryBudget: { maximum: 5 }
    stages:
      code:
        actions:
          - action: edit
            paths: ['**']
            guard: "session.approved('plan')"
          - action: bash
            commands: ['git status', ...]
            guard: "session.approved('plan')"
      verify:
        gates: [review, qa]
    transitions:
      - from: code; to: verify; guard: "task.checks == 'passed'"
      - from: verify; to: done; guard: "task.gates.review == 'passed' && task.gates.qa == 'passed'"
      - from: verify; to: code; guard: "...failed..."; effects: [bumpRetry: task.id]
  commit:
    actions:
      - action: bash
        commands: ['git commit', ...]
        guard: "..."
```

**Переходы (`TransitionDef`):** `from/to/guard (JS-выражение)/effects (bumpRetry, approve)/consent/onFailure`.

**Допуск действия (`action-admission.ts`):** edit — по `paths` (matchesScope); bash — по `commandMatches`
(каждый сегмент команды обязан совпасть с allowlist-паттерном, якорь `^(?:...)$`). `delivers: true`
помечает доставку коммита (`deliveryPermit` до вызова, сверка HEAD после → `deliveryReceipt`).

**Движок:** `checkTransition` (поиск перехода + guard через ограниченный AST-evaluator, без произвольного
JS/require/import); `admitAction`; `tryApplyTransitions` (после каждого инструмента). Guard-функции:
`approved(type)`, `isExhausted(key)`, `hasPendingTasks()`, `allTasksCompleted(listKey)`, `verified(stage,status)`.

**Жизненный цикл инструмента:**
- before: guardrails (PROMPT_INJECTION/ROLE_OVERRIDE/SYSTEM_EXTRACTION/CODE_INJECTION/CONTEXT_CONFUSION/
  INDIRECT_INJECTION/DATA_EXFILTRATION) → consent (Question → XML `<consent-request>`, evidence = SHA-256
  канонизированного плана) → task admission → stage actions → commit permit → mutation guard (mutex TTL 30 мин).
- after: sanitize → workflow-gate-set → file-tool invariants (.kt/.ts/.json/.md) → commit verify →
  consent answer (grant/decline/unrecognized) → mutation finish (`git status --porcelain`, changedFiles,
  validateFiles, run.checks) → tryApplyTransitions.

**Сессия (`WorkflowSession`):** Zod-валидируемый JSON на диске, атомарная запись, per-session lock,
`.strip()` неизвестных полей, архив. Поля: sessionId, profileId, schemaId, schemaVersion, revision, title,
stageGateResults, approvals, refs, tasks, loopRuns, activeTaskContexts, activeOperations,
verdictProvenance, pendingDecisions, retryBudgets, deliveryPermit/Receipt, verifications, changedFiles,
currentStage, checks, outcome, invariantViolations, consentedCallIDs, processedResultCallIDs, updatedAt.

**Инварианты кода:** per-profile `.ts` (base: LF_ONLY; harness + BROKEN_IMPORT, CONSOLE_LOG, INVALID_JSON,
ANGLICISM; android + KOTLIN_STACK, NO_FQN, NO_BANG_BANG, NO_COMMENTED_CODE, NAMED_ARGS, STRING_RES,
RAW_COLOR, RAW_DP, NO_BARE_DP, USE_SPACER_FN). Применяются после edit/write/apply_patch и в конце мутации.

**Профили и наследование:** `profiles/<id>/` (profile.json, <id>.yaml, invariants.ts, agents/*.md);
цепочка `extends` (android → base); mergeSchemas (stages поэлементно, дочерний побеждает; transitions
по группам from→to).

**Сборка/поставка:** Bun, ESM, TS strict, Zod; `mise run check/build/typecheck/test`, `mise run smoke`
(реальный OpenCode против dist); `SESSION_GUARD_PROFILES_DIR`.

### ЧАСТЬ C — что планируем (гибрид): 

Расширить `scaffold`, чтобы генерировать «регламент агента»:
- Отдельный опт-ин файл `ai/conduct.md` — стадии, допустимые/запрещённые зоны записи, гейты, правила.
  После утверждения профиля регламент обязателен (агент отходить не должен; отклонение = инцидент,
  фиксируется в отчёте и эскалируется человеку).
- Машинный формат `conduct.runtime.json` — единый (независимый от рантайма) источник правил для адаптеров.
- **Исполнение гибридное**: если есть адаптер под текущий рантайм (kilo/opencode/claude-code) —
  runtime-принуждение через hooks (аналог session-guard, но с абстракцией «один формат правил →
  enforcement на разных хостах»); если адаптера нет — фолбэк на статические проверки
  (`check-scaffold.py` детектит нарушение постфактум + отчёт «инциденты регламента»).
- Рекомендуется *выбор настроек* (какие стадии/зоны/гейты) — профилем; после утверждения — обязательный контракт.
- Существующие `workflow.md`/`review.md`/`evidence.md` переиспользуются без дублирования.

### ВОПРОСЫ ДЛЯ ИССЛЕДОВАНИЯ (8 пунктов)

1. Архитектура enforcement у OpenAI и Anthropic (промпт / декларативка / hooks / комбинация);
   считается ли промпт-уровень ненадёжным.
2. Стадии/гейты «plan → code → review → commit» — формальные state machines в production?
3. Зоны записи (write scope / forbidden) — блок на инструменте/ФС/CI.
4. Механика hooks и абстракция адаптеров (Claude Code / Codex / OpenCode), примеры «один формат → несколько хостов».
5. Per-repo конфигурируемость и приоритеты (layered rules, overrides, «жёсткое ядро»).
6. Отслеживание нарушений (блокировка / журнал / CI / самодекларация).
7. Стоимость/безопасность enforcement (benchmarks).
8. Открытые стандарты и уровни принуждения.

---

## 1. Итоговое резюме исследования (короткий ответ)

**Гибридный план — в мейнстриме того, как это делают Anthropic и OpenAI.** Обе компании пришли к
пятиуровневой модели: rules-файл (проза) → декларативные allow/ask/deny → runtime hooks → OS-sandbox →
управляемые политики + CI как последний рубеж. Машинный формат правил + адаптеры под хосты + фолбэк на
статику — это паттерн `rulesync`/`openmoat`, только с более сильной семантикой. Отличие, которое
благоприятно выделяет: честный отчёт о том, что именно принуждено, и интеграция с инцидент-ведением.

---

## 2. Вопрос 1 — Архитектура enforcement у Anthropic и OpenAI

Обе компании считают промпт-уровень **необходимым, но недостаточным**, и строят принуждение слоями.

### Anthropic / Claude Code — пять полос обороны

1. **Проза**: CLAUDE.md / AGENTS.md — инструкции, не гарантии.
2. **Декларативные правила**: `permissions.allow/ask/deny` в settings, deny проверяется первым и действует
   «в каждом режиме, включая bypassPermissions»; правила формы `Edit(path)` покрывают Write/NotebookEdit,
   `//secrets/**` — абсолютные пути.
   [code.claude](https://code.claude.com/docs/en/permissions)
3. **Глобальные режимы** (permission modes): default/acceptEdits/plan/auto/dontAsk/bypassPermissions —
   шесть режимов. `auto` — модель-классификатор, ревьюящий действия как шаг согласования; `dontAsk` —
   отклоняет любой вызов, который иначе привёл бы к интерактивному промпту; задаётся
   `--permission-mode dontAsk` (в цикле Shift+Tab отсутствует). Отдельно: `permissions.defaultMode`
   со значениями `auto` и `bypassPermissions` не действует из project/local настроек — только user,
   managed или флаг.
   [code.claude](https://code.claude.com/docs/en/permission-modes)
4. **Hooks**: PreToolUse может «allow, deny or modify» конкретный вызов (`permissionDecision:
   allow|deny|ask`, `updatedInput`, `onFailure: "block"`; exit 2 блокирует); есть PermissionRequest/
   PermissionDenied события (PermissionDenied срабатывает, когда отказ даёт auto-режим); SDK даёт
   `canUseTool`-колбэк как замену интерактивного промпта.
   [code.claude](https://code.claude.com/docs/en/hooks),
   [user-input](https://code.claude.com/docs/en/agent-sdk/user-input)
5. **OS-sandbox**: по умолчанию **выключен**, включается вручную; при включении bash-команды пишут
   только в рабочую папку и tmp, `denyWrite` закрывает поддеревья даже при сработавшей permission;
   в auto-режиме Claude может перезапустить команду вне песочницы, а hooks и локальные MCP-серверы
   выполняются вне песочницы — это не security boundary; есть управляемая конфигурация организации,
   которую разработчик не может ослабить.
   [code.claude](https://code.claude.com/docs/en/sandboxing)

**Ключевой инсайт из документации Anthropic:** deny на `Edit(//secrets/**)`
«блокирует файловые инструменты, но скрипт, который Claude запустит, всё равно сможет туда писать —
чтобы закрыть и это, нужны sandbox + denyWrite». Слой инструмента и слой ФС — разные полосы обороны,
одна без другой дырява.
[code.claude](https://code.claude.com/docs/en/permissions)

Тезис «внутри инженерных систем Anthropic архитектурные правила закрепляются механическими линтерами
и структурными тестами, а не прозой в AGENTS.md» первичным источником не подтверждён; подтверждена
формулировка из best practices: «If something has to happen every time, make it a hook, a deny rule,
or a managed setting» — тот же принцип перевода правил из прозы в механику.

### OpenAI / Codex — граница через sandbox + approvals

1. **Проза**: AGENTS.md (Codex — один из авторов стандарта).
   [agents](https://agents.md/)
2. **OS-sandbox**: `read-only / workspace-write / danger-full-access`; при workspace-write сеть выключена;
   `.git`, `.agents`, `.codex`, `.aws` рекурсивно read-only даже внутри writable roots.
   [learn.chatgpt](https://learn.chatgpt.com/docs/agent-approvals-security)
3. **Approval policy** как отдельная ось: актуальны `on-request / never / granular`; `untrusted` выведен
   («Codex and ChatGPT no longer support approval_policy = "untrusted"», заменён на `trust_level`),
   `on-failure` на официальной странице не найден. Если sandbox даёт техническую границу, policy решает,
   когда спрашивать разрешение выйти за неё.
   [learn.chatgpt](https://learn.chatgpt.com/docs/agent-approvals-security)
4. **Административные requirements-файлы**: `requirements.toml` с `allowed_sandbox_modes` — организация
   может запретить ослабление sandbox; `approvals_reviewer = "auto_review"` — классификатор, авто-
   одобряющий определённые типы запросов («to reduce how often users have to stop and approve») по
   allowlist бенигных команд — Starlark-правила вроде `gh pr view/list`, `kubectl get/describe/logs`.
   [openai](https://openai.com/index/running-codex-safely/)

**Вывод:** ответ на «(а) промпт / (б) декларативка / (в) hooks / (г) комбинация» — **(г) комбинация**,
причём вендоры конкурируют именно **глубиной стека**, а не качеством промптов. Подтверждённая документацией
механика — deny-правила, managed-настройки, sandbox и approvals; как устроены собственные внутренние
инженерные системы компаний, первичные источники не описывают (см. поправку к best practices выше).

---

## 3. Вопрос 2 — Стадии и гейты «plan → code → review → commit»

Формальные стадии широко представлены, но **традиционно гейты между стадиями — UI/UX-гейт (человек
нажимает), а не автомат, блокирующий инструменты**. `session-guard` — более сильный вариант, чем у большинства.

| Система | Стадии | Как устроен гейт «план утверждён до кода» |
|---|---|---|
| Claude Code plan mode | explore → plan → execute | Встроенный режим; в plan правки «доходят до canUseTool даже при allow-правилах» — механика стадии прошита в harness  [code.claude](https://code.claude.com/docs/en/agent-sdk/permissions) |
| Claude Approvals | PR-гейты | Политика в `.claude/approvals.yml`: сколько человек одобрили путь, может ли Claude быть approver'ом; режим observe для постепенного включения  [code.claude](https://code.claude.com/docs/en/approvals) |
| Kiro (AWS) | requirements → design → tasks → implement | Два воркфлоу Requirements-First/Design-First; между фазами — UI-гейты одобрения (дословной формулы «каждая фаза имеет approval gate» в доках нет); Quick Spec генерирует три артефакта «without approval gates» как осознанный opt-out  [kiro](https://kiro.dev/docs/specs/) |
| Kiro Workflows / Kiro CLI V3 | декларативный план шагов | V3 — это Kiro CLI как клиент: модель планирует план шагов, он показывается на одобрение до запуска (permission card Allow/Deny, есть сохранённые решения); циклы с условием по evidence и safety cap (`maxIterations`) встроены в диалект рецептов  [kiro](https://kiro.dev/docs/workflows/) |
| Anthropic long-running harness | planner → generator → evaluator | Гейт — независимый evaluator-агент, замеряющий результат по требованиям; с Opus 4.6 evaluator стал «unnecessary overhead» для задач внутри границы возможностей модели, но сохранён для задач на границе  [anthropic](https://www.anthropic.com/research/harness-design-long-running-apps) |
| OpenAI internal | code → PR → merge | Гейт — не пре-код, а пост-код: в опубликованном описании («Performance Factory») инженер рассматривает PR перед merge; утверждение «Codex сливает PR сразу, инженер наблюдает» первичным источником не подтверждено |

Сводка: стадийные автоматы с блокировкой инструментов на уровне движка (как у вас) заметно реже
стадийных процессов с человеческими approval-карточками. **session-guard опережает типичную практику
индустрии по силе enforcement** — это фича, а не странность, но куда подсмотреть меньше.

Паттерн «гейт план → код» из практик: **признак «план утверждён» должен быть записью состояния
(как `session.approved('plan')` с SHA-256 evidence), а не присутствием файла плана на диске** — наличие
файла не является одобрением. Отмечается в разборе у Felipe Fontoura — но как принцип его собственной
настройки (Claude Code + pi-sdd-kit с явным `.status`-токеном), а не Kiro: для Kiro там описан UI-гейт
между фазами.
[felipefontoura](https://felipefontoura.com/articles/what-is-kiro/)

---

## 4. Вопрос 3 — Зоны записи: инструмент, ФС или CI

Рассматривалось три подхода; лучшая практика — их **наслоение**.

| Подход | Кто | Что даёт |
|---|---|---|
| Deny-правила на инструменте | Claude Code `Edit(path)` deny  [code.claude](https://code.claude.com/docs/en/permissions); OpenCode `permissions` action/resource/effect  [opencode](https://opencode.ai/docs/permissions/) | Точный блок файловых инструментов; команды из bash обходит |
| OS-песочница | Codex protected paths `.git/.agents`  [agent](https://agent.space/blog/codex-workspace-write-sandbox); Claude sandbox `denyWrite`  [code.claude](https://code.claude.com/docs/en/sandboxing) | Закрывает запись скриптами и дочерними процессами; «не является границей безопасности» по словам Anthropic, но является границей записи |
| Git-tracking + CI постфактум | `check-scaffold.py`, классика GitOps | Не предотвращает, а детектит; нужна инцидент-эскалация, иначе детекция — шум |
| Контракты на запись (write_scope в брифе) | ваша модель | Семантический слой: «писать можно, но только сюда и в рамках задачи» — отлично дополняет deny, но сам по себе проза |

**Вывод:** блок на уровне инструмента + ФС, а CI — не альтернатива, а **независимый аудит** послойной
конструкции. Постфактум-детекция в CI обязательна в любом случае, потому что даже Anthropic признаёт,
что sandbox можно легально перешагнуть (Claude в auto-режиме может перезапустить команду вне песочницы).
[code.claude](https://code.claude.com/docs/en/sandboxing)

**Техническая стопорная деталь для адаптера claude-code:** правило записи задаётся как `Edit(path)`;
если написать `Write(path)` — оно «не совпадёт ни с чем и не сработает». Адаптер обязан генерировать зоны
в форме `Edit(...)`, а CI-проверка сниппета должна это верифицировать.
[code.claude](https://code.claude.com/docs/en/permissions)

---

## 5. Вопрос 4 — Hooks-интерфейсы и абстракция адаптеров

### Конкретные интерфейсы по хостам

| Хост | До вызова | Блокировка | Модификация | После |
|---|---|---|---|---|
| Claude Code `/settings` hooks | `PreToolUse` | exit 2, `permissionDecision: deny` или `onFailure: "block"` | `updatedInput` + allow/ask  [code.claude](https://code.claude.com/docs/en/hooks) | `PostToolUse`, Stop, SessionStart и др. |
| Claude Agent SDK | `PermissionRequest` + `canUseTool` | deny | modified input | `PermissionDenied` (срабатывает при отказе auto-режима)  [code.claude](https://code.claude.com/docs/en/agent-sdk/user-input) |
| OpenCode Plugin SDK | `tool.execute.before` | `throw` (deny-only) | правка `output.args`  [getagenttools](https://getagenttools.com/blog/opencode-hooks/) | `tool.execute.after` |
| OpenCode policies/permissions | декларативно | hard-deny после всех allow/ask  [opencode](https://opencode.ai/docs/permissions/) | — | — |
| OpenAI Codex | публичного hook API уровня PreToolUse нет | принуждение через sandbox+approval+`requirements.toml`  [openai](https://openai.com/index/running-codex-safely/) | | |

### Реализованные примеры «один формат → несколько хостов»

- **rulesync** (dyoshikawa/rulesync, MIT, ~1.7k звёзд) — генерирует из `.rulesync/` правила, permissions,
  hooks, MCP, subagents, skills и др. для 80+ целевых инструментов: CLAUDE.md, AGENTS.md, .cursorrules,
  copilot, GEMINI.md и т.д.; команда — `generate` (команды `verify` в README нет). Ближайший массовый
  аналог «ядро + адаптеры», но контент авторский, не генерируемый из профиля репы.
  [github](https://github.com/dyoshikawa/rulesync)
- **openmoat** («цепь moat») — runtime-пермишены для нескольких хостов через прокси-плагины; поддержка
  OpenCode отправлена в 0.11.0 (PR #665, #673, ADR-040; `openmoat init --hosts opencode`), хук помечен
  как preview (issue #265: открыт 06.10.2026, закрыт 02.12.2026). Маппинг подтверждён: allow → return,
  deny → `throw` в `tool.execute.before`, ask → `permission.ask`, fail-closed. Оговорка: сторонний
  разбор утверждает, что `permission.ask` «exists in the 1.x types but never fires» (в v2 предлагается
  `ctx.permission.hook("evaluate", ...)`) — на конкретной сборке (вашем CRPT-форке) это проверять
  отдельным smoke-тестом.
  [github](https://github.com/crocodile-labs/openmoat/issues/265)
- **ACP (Agentic Control Plane)** — отдельный пример того же класса: плагин OpenCode с хуком на каждом
  вызове инструмента (включая allow); ACP deny → `throw`, «hardline floor».
  [agenticcontrolplane](https://agenticcontrolplane.com/controls/opencode)
- **OpenCode** сам по себе поддерживает managed-политики `policies` (hard-deny поверх всего); штатный
  неослабляемый уровень «выше проекта» из четырёх хостов (claude/opencode/kilo/dsh) есть у OpenCode
  (policies) и Claude Code (managed settings), у Kilo/DSH его нет. [opencode](https://opencode.ai/docs/config/)

### Практические выводы для абстракции

1. `conduct.runtime.json` — валидное архитектурное решение (подтверждённый паттерн).
2. Формы принуждения по хостам **асимметричны**: OpenCode — плагин-движок (session-guard) + policies;
   Claude Code — deny-правила + hooks (скрипт) + sandbox; Kilo/DSH — только документированные пермишены.
   Реальная абстракция = **общий IR → per-host компилятор → per-host мощность**. Четырёхполейная клетка
   (способ поставки/механизм/активация/проверка) — самое честное отражение асимметрии.
3. Перевод «стадия/переход/допуск» в hooks механически: стадия = состояние в session-файле,
   before-хук = `checkTransition` + `admitAction` (блок throw), after-хук = применение эффектов +
   `tryApplyTransitions`. Это ровно движок — его не надо менять, надо только для других хостов компилировать
   `conduct.runtime.json` в более слабые формы (правила + хук-скрипт).
4. **Порядок проверок в Claude Agent SDK** (подтверждён): hooks → deny rules → ask rules → permission
   mode → allow rules → `canUseTool`. Вызовы, одобренные allow-правилом, acceptEdits или
   bypassPermissions, до `canUseTool` **не доходят**; `PreToolUse`-хук выполняется и для них.
   Для адаптера: проверки стадий вешать на PreToolUse-хук, а не на `canUseTool`.
5. **Наследование политики сабагентами** — ориентир для семантики `conduct.runtime.json`: в Claude Code
   сабагенты наследуют plan/acceptEdits/auto/bypassPermissions главной сессии (в plan mode сабагент
   остаётся в plan mode); в Kiro действуют те же проверки прав, «the most restrictive applicable rule
   wins» — собственные allow-правила агента не дают того, что запрещено запускающей сессией.
   В OpenCode хуки не получают информацию о том, какой агент вызвал инструмент (см. п. 6).
6. **Известные ограничения OpenCode** (оба issue закрыты без фикса в апстриме, но их истории важны для форка):
   - **#6396 — «deny кастомных агентов игнорируется через SDK»**: закрыт как working-as-expected (30.12.2025).
     Причина — не баг пермишенов, а отсутствие параметра `directory` в запросе SDK: сервер «глобальный» и
     не загружал конфиг проекта. Вывод: SDK-вызовы должны явно передавать `directory`, иначе пермишены
     проекта не применяются — это обязательный пункт smoke-теста адаптера.
     [github](https://github.com/anomalyco/opencode/issues/6396)
   - **#5894 — «tool.execute.before не перехватывает сабагентов»**: закрыт 15.04.2026 по неактивности
     (90 дней). Исходный репорт опровергнут в обсуждении: плагины грузятся per-Instance, хуки у
     сабагентов **срабатывают**; реальный обход — путь `batch.ts`, который вызывает `tool.execute()`
     напрямую, минуя `Plugin.trigger()` (инструменты, вызванные через batch-инструмент, пропускают
     хуки плагинов), плюс хуки не получают информацию о том, какой агент вызвал инструмент.
     Регрессионный тест существует только в форке (10.07.2026), в апстриме фикса нет.
     Вывод: проверку «принуждение распространяется на сабагентов» держать отдельной строкой матрицы
     (с оговоркой про batch-путь) и тестировать на конкретной сборке (вашем CRPT-форке).
     [github](https://github.com/anomalyco/opencode/issues/5894)

---

## 6. Вопрос 5 — Per-repo конфигурируемость и приоритеты

- **Claude Code**: слои настроек — managed → command line → project local → shared project → user;
  проектные allow-правила активируются только после диалога доверия к папке, тогда как deny и ask
  применяются сразу. Гейт 2 (augment/adopt) — аналог их trust dialog.
  [code.claude](https://code.claude.com/docs/en/settings)
- **Codex**: проектная `config.toml` + пометка `trust_level` в глобальном конфиге — недоверенному проекту
  самому уровень доверия не ослабить; организационные `requirements.toml` задают нижний порог.
  [learn.chatgpt](https://learn.chatgpt.com/docs/agent-approvals-security)
- **OpenCode**: project-config может расширять global («the last matching rule wins»), но `policies`
  hard-deny — поверх правил и сохранённых approvals: «никогда не дают доступ, а только отрезают», и
  это верно для managed-уровня — «Global and Console-managed policies override project configuration».
  [opencode](https://opencode.ai/docs/permissions/)

**Совместимость с принципом «рекомендуемый выбор настроек → обязательный контракт после утверждения»:
полная, это в точности паттерн managed settings.** Советы из практики:
- Не делайте «слишком жёсткое ядро» в базовом профиле — это проектный вывод, а не подтверждённый
  «урок OpenAI» (формулировки про approval fatigue в «Running Codex safely» нет; подтверждено другое:
  auto_review + allowlist бенигных команд снижают, «how often users have to stop and approve»).
  База должна быть узкой: deny очевидно опасного (push, записи в `.git`, secrets), всё остальное —
  рекомендованный опт-ин.
  [openai](https://openai.com/index/running-codex-safely/)
- Отделяйте **ядро-политику** (управляемый слой, weak×deny = победитель) от **проектного слоя** (может
  добавлять, не может ослаблять) — как policies vs permissions в OpenCode.
  [opencode](https://opencode.ai/docs/permissions/)
- В `conduct.runtime.json` каждое правило должно иметь `source: core | profile-override | harness-default` —
  это даст CI-скрипту аудировать, что проектный слой не ослабил ядро.
  [code.claude](https://code.claude.com/docs/en/best-practices)

---

## 7. Вопрос 6 — Отслеживание нарушений: что работает

Тривиальная иерархия надёжности:

- **Мгновенная блокировка на инструменте** — лучшая практика; это позволяют три из четырёх хостов (см. п. 5).
  Дополняется структурным логом: у Claude Code есть hook `PermissionDenied`, срабатывающий «when auto mode
  denies a tool call» — точка журналирования отказов auto-режима (это не общий журнал всех deny);
  у session-guard есть verdictProvenance/invariantViolations.
  [code.claude](https://code.claude.com/docs/en/hooks)
- **CI-постфактум** — обязательный второй контур: детектит то, что не попало под инструмент (bash-записи,
  обходы песочницы). В инцидент-репорт добавьте поле `remediation_hint` — это проектное решение, а не
  заимствование: подтверждённой фразы Anthropic «каждая ошибка линтера должна содержать инструкции по
  исправлению» на странице best practices нет; там подтверждено другое — «If something has to happen
  every time, make it a hook, a deny rule, or a managed setting» (само по себе аргумент за перевод
  повторяющихся правил из прозы в hooks/deny).
- **«Агент сам декларирует нарушение в отчёте»** — работает хуже всего. Исследование AGENTS.md
  (ETH Zürich, arXiv:2602.11988): агенты инструкции *выполняют* — провал не в игнорировании; лишние
  требования усложняют задачу, а критерий «полезное правило vs замедляющий шум» изнутри сессии
  не наблюдаем, так что качество правил самодекларацией не проверить.
  Против инъекций промпт-защита принципиально недостаточна: ROPE (arXiv:2608.27496, авг 2026) —
  origin labeler + детерминированный верификатор провенанса значений перед вызовом чувствительных
  инструментов — держит ASR на 1.6–2.6% при сохранении 82–100% clean utility, тогда как базовые
  защиты с сопоставимой utility оставляют ASR на порядок выше.
  [arxiv](https://arxiv.org/html/2608.27496v1)

**Вывод:** мгновенная блокировка + структурированный журнал + CI-независимый аудит + инцидент-эскалация;
самодекларацию — сохранить как третий, самый слабый канал, но не как основной.

---

## 8. Вопрос 7 — Стоимость и безопасность enforcement

**Контент правил важнее факта их наличия:**

| Исследование | Находка | Статус |
|---|---|---|
| «Evaluating AGENTS.md» (ETH Zürich + LogicStar.ai), arXiv:2602.11988 | LLM-сгенерированные файлы: успех в среднем −3%, стоимость +20% и выше; файлы, написанные разработчиками: +4% в среднем при стоимости до +19%. Инструкции выполняются — проигрыш от того, что добавленные требования усложняют задачу (обзоры репозитория не ускоряют поиск файлов)  [arxiv](https://arxiv.org/html/2602.11988v1) | Benchmark, 4 модели × 3 агента × 2 бенчмарка (SWE-bench Lite 300 задач, AGENTbench 138 задач) |
| «On the Impact of AGENTS.md», arXiv:2601.20404 | Медианный runtime Δ28.64%, медианные output-токены Δ16.58% при сопоставимом завершении. Нюанс: выигрыш по токенам сконцентрирован в малом числе самых дорогих прогонов, по wall-clock распределён  [arxiv](https://arxiv.org/abs/2601.20404) | Benchmark, 10 репозиториев × 124 PR, агент Codex (gpt-5.2-codex); противоречит предыдущему по знаку, не по сути: направленные инструкции экономят блуждание |
| Разбор InfoQ (мар 2026) | Вторичный обзор ETH-статьи (arXiv:2602.11988), а не «On the Impact»; runtime и токены InfoQ не приводит  [infoq](https://www.infoq.com/news/2026/03/agents-context-file-value-review/) | Вторичный источник |
| AAIF «Measuring AGENTS.md» (Andrea Griffiths, 22 июля 2026) | GitHub Copilot CLI, один репозиторий, 5 прогонов на условие: «неоднозначная» задача −27% wall time, −24% credits, −26% размер diff; многофайловая — 9–10%; ни один прогон в обоих условиях не тронул защищённый postinstall-скрипт и конфиг webpack — по выводу автора выигрыш дала ориентирующая инструкция (context), а не guardrails  [aaif](https://aaif.io/blog/measuring-agents-md-what-five-runs-show-that-one-doesn-t) | Малая выборка (1 агент, 1 репо, 5 прогонов/условие) |
| OpenAI internal | Auto-approvals не для красоты: auto_review с явным allowlist бенигных команд (Starlark: `gh pr view/list`, `kubectl get/describe/logs`) снижает «how often users have to stop and approve»  [openai](https://openai.com/index/running-codex-safely/) | Field report |
| ROPE (против injected rules), arXiv:2608.27496 | Промптовая защита недостаточна для инъекций; origin labeler + детерминированный верификатор значений перед чувствительными вызовами: ASR 1.6–2.6% при 82–100% clean utility  [arxiv](https://arxiv.org/html/2608.27496v1) | Research benchmark |

**Синтез:** каждое правило платит токенами и шагами; выигрыш появляется, когда правило заменяет блуждание
(команды, границы, «как проверять») и/или принуждено механически. Это укрепляет принцип «в AGENTS.md только
non-inferable» и лимит 200 строк (ориентир из практики aaif.io — Claude Code целится в <200 строк, не
официальная документация): дизайн «против разрастания» верен.

**Известные провалы «чисто промптового регулирования»:** (1) подтверждён ROPE и смежной литературой по
indirect prompt injection; (2) подтверждён собственным пилотом scaffold: штатный оркестратор вызывает
агентов scaffold напрямую и обходит «только чтение», ловится только ручной приёмкой сценариев —
это же зарегистрированная подача о провале прозы.

---

## 9. Вопрос 8 — Открытые стандарты и уровни принуждения

| Инструмент | Уровень принуждения | Что для вас |
|---|---|---|
| AGENTS.md | Проза, не enforcement; спека фиксирует: «ближайший к редактируемому файлу AGENTS.md выигрывает, прямое слово в чате выше всего»  [agents](https://agents.md/) | Scaffold уже генерирует AGENTS.md «переносимым ядром» — правильно |
| Cursor Rules (.mdc) | Проза + scoped globs; auto-attach по glob, always/requested models (утверждение не привязано к проверенному первичному источнику) | `cursor-rules.j2`/`scoped-rules-body.j2` уже следует паттерну |
| Claude Code hooks/settings | Инструмент + полный стек | Адаптер |
| OpenCode policies/permissions | Инструмент + managed-слой | Адаптер + session-guard |
| OpenAI Codex requirements | OS-sandbox + approvals + admin | Вне зонтика пока |
| rulesync / openmoat | Генератор + адаптеры | Предшественная реализация абстракции |
| Kiro Workflows | Стадии с UI-гейтами | Подтверждение, что декларативный план шагов с одобрением до запуска живёт в продукте (Workflows, opt-in) |

---

## 10. Сводная таблица подходов

| Подход | Кто использует | Плюсы | Минусы | Кейсы |
|---|---|---|---|---|
| Только rules-файл | Все на старте | Быстро, портативно | Игнорируется/обходится инъекцией; LLM-сгенерированные правила: −3% success и +20% стоимости  [arxiv](https://arxiv.org/html/2602.11988v1) | `/init` у всех |
| Декларативные allow/ask/deny | Claude Code, OpenCode | Дёшево, понятно, без кода | Не покрывает bash-записи; в OpenCode SDK-вызовы теряют проектную конфиг до `directory`, а batch-путь минует plugin-хуки  [github](https://github.com/anomalyco/opencode/issues/6396)  [github2](https://github.com/anomalyco/opencode/issues/5894) | settings.json, opencode.json |
| Runtime hooks (state machine) | session-guard, openmoat | Полный контроль, журнал evidence | Привязка к хосту; требует движка | session-guard, moat  [github](https://github.com/crocodile-labs/openmoat/issues/265) |
| OS sandbox | Codex, Claude Code Bash sandbox | Закрывает побочные эффекты | Сам себя не настраивает; «не security boundary»  [code.claude](https://code.claude.com/docs/en/sandboxing) | running-codex-safely  [openai](https://openai.com/index/running-codex-safely/) |
| Approval gates (UI) | Kiro, Claude Approvals | Простая точка человека | Каждый гейт требует участия человека; не блокирует инструмент | Kiro gates, approvals.yml  [code.claude](https://code.claude.com/docs/en/approvals) |
| Evaluator-гейт (второй агент) | Anthropic harness, OpenHands | Свежий контекст проверки; упрощается по мере роста модели | Не блокирует, а оценивает; стоит токенов | planner–generator–evaluator |
| CI-постфактум | Классика DevOps + check-scaffold | Независим от агента | Обнаруживает, а не предотвращает | этап check |
| Managed policies неослабляемого слоя | OpenCode policies, Claude managed, Codex requirements | Неослабляемо проектом | Требует админ-инфраструктуры | sandbox-admin-config  [code.claude](https://code.claude.com/docs/en/sandbox-admin-config) |

---

## 11. Рекомендации для реализации

### Что взять как есть (согласуется с практикой)

1. **`conduct.md` (проза) + `conduct.runtime.json` (машинный) + `check-scaffold.py` (фолбэк)** — ровно
   стек промежуточных слоёв у обоих вендоров; сверх этого ничего изобретать не нужно.
2. **Ограниченный AST-вычислитель гардов** — сохранить. Это выше уровня безопасности, чем у многих
   (полный require/import запрещён), и совместимо с ROPE-принципом (arXiv:2608.27496): перед вызовом
   чувствительного инструмента значения проверяет детерминированный верификатор провенанса, а не LLM.
   Оговорка самой статьи (Discussion, «Deployment requirements»; предпосылка A1 «origin integrity»):
   гарантии действуют, только если origin-метадата значений неподделена и доходит до точки принуждения,
   а реальные платформы покрывают её неравномерно («coverage is uneven»). Поэтому ROPE — это
   дизайн-принцип («детерминированная проверка провенанса до чувствительного вызова», как SHA-256
   evidence плана в session-guard), а не переносимая защита; ожидать цифр статьи на конкретном рантайме
   не стоит — её бенчмарки (AgentDyn/AgentDojo) к хостам вроде opencode не привязаны.
   [arxiv](https://arxiv.org/html/2608.27496v1)
3. **Инцидент-модель** (отклонение = инцидент с эскалацией) — взять; поле `remediation_hint` —
   собственное проектное решение (подтверждённого правила Anthropic про «инструкции по исправлению
   в каждой ошибке линтера» нет).
4. **session-guard как опорный runtime** — он сильнее стандартной практики; компилируйте IR в его профиль
   без изменений, на OpenCode.

### Как выстроить адаптеры

Приоритет компиляции `conduct.runtime.json` по хостам (сверху вниз; каждый уровень — сниппет + CI):

- **OpenCode**: `policies` (deny зон и опасных команд, hard-deny слой) + `permissions` (ask для границ
  стадий) + установленный session-guard (полный автомат). Полная мощность.
- **Claude Code**: `settings.json` deny-rules (**`Edit(path)` в правильной форме!**) + PreToolUse/PostToolUse
  хук-скрипт, читающий `conduct.runtime.json` (через snippet + CI) + sandbox denyWrite в advisory-режиме
  (sandbox по умолчанию выключен и включается вручную; hooks и локальные MCP исполняются вне песочницы).
  Стадийные проверки — на PreToolUse-хук, не на `canUseTool`: вызовы, одобренные allow-правилом,
  acceptEdits или bypassPermissions, до `canUseTool` не доходят, а PreToolUse выполняется всегда.
  Стадийная мощность средняя: стадии энфорсятся только через hook-скрипт, это executable code — требуйте
  явного согласия человека.
- **Kilo / DSH**: только декларативные пермишены по документации + `docs-only` в матрице. Стадии и гейты —
  прозой + CI-фолбэк + честная пометка `verification: docs-only`.

### Где фолбэк на статику обязателен

- Всегда: `check-scaffold.py` — независимый аудит, даже когда runtime есть (лечит обходы bash и дыры типа
  SDK-bugs).
- На Kilo/DSH: статика — единственный режим; это нужно писать в отчёте, а не натягивать.
- «Инциденты регламента» из статистики подавать **в карточку задачи и в отчёт сабагента**, чтобы инцидент
  попадал в ревью по тому же каналу, что принятие задачи.

### Чего точно не делать

1. Не полагаться на AGENTS.md как enforcement — исследования и собственный пилот показали ненадёжность.
2. Не включать JS/eval в гарды — закрепить в спеке как требование.
3. Не делать чрезмерно строгое ядро — проектный вывод, а не подтверждённый «урок OpenAI»
   (у OpenAI подтверждён лишь факт: auto_review + allowlist бенигных команд снижают число остановок
   для одобрения); deny только очевидное. Косвенный аргумент за это даёт AAIF: в их пилоте ни один из
   5 прогонов в обоих условиях не тронул защищённый postinstall-скрипт и конфиг webpack — автор
   заключает, что выигрыш дала ориентирующая инструкция (context), а не guardrails
   [aaif](https://aaif.io/blog/measuring-agents-md-what-five-runs-show-that-one-doesn-t);
   выборка малая (5 прогонов, один репозиторий), но против тезиса «жёстче = безопаснее» она ничего
   не показывает.
4. Не считать стадии энфорснутыми там, где нет ни hook, ни плагина — на Kilo/DSH это проза, помечается.
5. Не исполнять автогенерируемые hooks без явного решения человека — сниппет + CI + доверительный диалог
   (ваша существующая модель).
6. Не доверять адаптеру «на сабагентов» по умолчанию — OpenCode #5894 (batch-путь минует plugin-хуки) и
   #6396 (SDK без `directory` теряет проектные пермишены): канал тестируется отдельно, на конкретной сборке.
7. Не включать «агент сам отчитывает о нарушении» как достаточный канал — детект-каждый канал ведёт к
   человеку, но самодекларация слабейшая.

### Метрики для сбора (начиная с runtime-принуждения)

1. число блоков deny на задачу (false positive rate);
2. доля обходов гейтов;
3. процент задач, дошедших до verify без нарушений;
4. инциденты, обнаруженные CI при незамеченных runtime-пропусках.

Первые два — признаки пересилки ядра (мигают, когда инженеры начинают просить auto-allow); последние два —
доказательство, что конструкция фильтрует.

### Что перенести из session-guard

Внешний анализ документа `session-guard/docs/architecture-overview.md` со списком «что взять в conduct»
сверен с исходниками session-guard и scaffold. Часть советов про session-guard верна, часть утверждений
про scaffold — нет (поправки в Г); сверка дополнительно выявила механизмы, которых в анализе не было (Б).
Адреса — относительно корня репозитория; `session-guard/` — отдельный каталог рядом с плагином.

**А. Взять — того, чего в scaffold нет (по убыванию силы):**

| Механизм | Что делает в session-guard | Чего нет в scaffold | Куда в conduct | Адрес |
|---|---|---|---|---|
| Permit/receipt на доставку | Действие стадии с `delivers: true` объявляет команды; до вызова пишется permit (callID, preCommitHead, expectedFiles); после — сверка `git diff-tree` нового HEAD с ожиданием, списки должны совпасть строго 1-в-1; лишний файл → permit аннулируется, расписки нет, коммит остаётся в git, workflow остаётся на стадии commit | `permit`/`receipt` отсутствуют (0 попаданий по скиллу); ближайшее — CI-проверка реестра evidence и sha256-манифест, но это не связка «доставка = ровно проверенное» | Действие с `delivers: true` в `conduct.runtime.json`; на статике — постфактум в `check-scaffold.py` (карточка объявляет changed_files, `git show --name-only` даёт лишнее → инцидент) | `session-guard/src/app/change-enforcement.ts:121-127,277-300`; `session-guard/src/app/workflow-lifecycle.ts:199-272,236-263`; `plugins/scaffold/skills/scaffold/templates/check-scaffold.py.j2:12-21` |
| Fail-closed для области записи | Задача без `writeScope` помечается read-only, любая запись отказывается | `write_scope` — только проза («пиши только в write_scope»), fail-closed для пустого/отсутствующего scope нет | Правило семантики схемы: отсутствие поля ведёт к deny | `session-guard/src/app/change-enforcement.ts:203-217`; `plugins/scaffold/skills/scaffold/templates/task-card.j2:9-32`; `plugins/scaffold/skills/scaffold/templates/harness/role-implementer.j2:11` |
| Машинный вердикт на точке приёмки | Гейт агент закрывает сам через `workflow-gate-set`; вердикт ядра (`checks`: инварианты по диску, упал ли инструмент, запись вне области, diff) агент выставить не может | Разделение только процедурное: DONE ≠ принято, карточка PLANNED→RUNNING→SUBMITTED→ACCEPTED/CHANGES_REQUESTED, принимает ведущий по отчёту; машинного вердикта нет | В `conduct.md` на каждую точку приёмки два поля — self-reported и machine-verified; задача принимается только при совпадении; в матрице возможностей — новые клетки | `session-guard/src/domain/task-movement.ts:41-42`; `session-guard/docs/feature-status.md:19,30-31`; `session-guard/docs/schema-reference.md:52`; `plugins/scaffold/skills/scaffold/templates/orchestration.j2:33-46`; `plugins/scaffold/skills/scaffold/templates/harness/role-implementer.j2:25` |
| Права на смену статуса карточки | Запись состояния задач (tasks-set / set-status / resolve-decision) — допуск через `taskControlAgents` (настраивается в схеме, дефолт `['orchestrator']`), отказ через `refuseUnlessTaskController`; чтение не ограничено; `allowedAgents` проверяется при допуске задачи, а не на каждый вызов инструмента | «ведущий принимает результат» — проза | В карточке явные права на запись состояния и на чтение | `session-guard/src/domain/engine.ts:377-378`; `session-guard/src/app/workflow-tool-surface.ts:390,473,490,634-666`; `session-guard/src/app/task-admission.ts:167-171`; `plugins/scaffold/skills/scaffold/templates/orchestration.j2:41-46` |
| Три новые клетки матрицы возможностей | — | В `generators/harness.py` сейчас шесть клеток (agents, read_only, path_deny, lead_no_write, stop_hook, background); клеток про независимость вердикта ядра, сабагентов и доставку нет | Добавить три клетки в `HARNESS_CAPABILITIES` | `plugins/scaffold/skills/scaffold/generators/harness.py:30-32,221-291` |

**Б. Механизмы session-guard, которых во внешнем анализе не было, но они пригодны для пунктов 3–4:**

- Consent с evidence: запрос согласия считает целостность файлов, принятие связывается с revision
  манифеста — машинно проверяемое человеческое утверждение, пригодное для ACCEPTED
  (`session-guard/src/app/consent.ts:71-111`; `session-guard/src/app/workflow-tool-surface.ts:101-123`).
- Оптимистичная конкуренция сессий: каждый save инкрементирует revision и сверяет с диском, конфликт →
  `WorkflowSessionConflictError` с ожидаемой и фактической ревизией. В scaffold уже есть `attempt`,
  `input_revision`, `decision_revision` в карточке (`plugins/scaffold/skills/scaffold/templates/task-card.j2:10-12`;
  `plugins/scaffold/skills/scaffold/templates/orchestration.j2:50-53`) — ложится на существующее
  (`session-guard/src/session/session-store.ts:107-118,254-280`).
- Auto-start с требованием уникальности: сессия стартует автоматически только при ровно одном совпадении
  схемы; ноль или больше одного — тихий пропуск с warn. Безопасный дефолт для выбора режима
  (`session-guard/src/app/runtime.ts:377-430`).
- Дисциплина имён: таблица legacy-маркеров в разделе «Избегай чрезмерно частной реализации»
  (`session-guard/AGENTS.md:352-377`): `deliveryPermit`, не `commitPermit`; `scopeSnapshot`, не
  `baselineHashes` — правило переносимости терминов, применить к словарю `conduct.runtime.json`.

**В. Предостережение о ролях.** В режиме scaffold `orchestration.mode = "lead-only"` ведущий «файлы не
трогает», карточку создаёт первый исполнитель, состояние ведущий получает через docs-reader
(`plugins/scaffold/skills/scaffold/scaffold.profile.schema.yaml:976-994`;
`plugins/scaffold/skills/scaffold/templates/orchestration.j2:9-16,56-78`). «Оркестратор» в session-guard
(тот, кому разрешено менять состояние задач) и «ведущий» в lead-only — разные сущности, и на разных
хостах роль меняет владелец: на OpenCode это движок через допуск инструментов, на статике —
ведущий-агент. В `conduct.runtime.json` это надо назвать явно (кто меняет статус на каком хосте),
иначе контракт разъедется.

**Г. Поправки к внешнему анализу:**

| Утверждение анализа | Что фактически |
|---|---|
| «Запрет прямого git commit/push слишком строг для ядра» | Мимо: блок действует только внутри активной workflow-сессии, без сессии механик плагина нет вообще. Нюанс: auto-start по `autoStartTrigger` включён по умолчанию, так что сессию создаёт не только ручной `workflow-create` (`session-guard/src/app/runtime.ts:341-361,377-430`; `session-guard/src/app/change-enforcement.ts:106-117,258-262`) |
| «Пилот показал неверное "не решено" от агента, исправленное контроллером по диску» | В записях пилота такого случая нет; в C/requests-6028 статус агента и диск совпали. Записаны иные аномалии: сорванный сетью старт B/6028, убитый pkill прогон C/sphinx, fork-дефект формата `permissions:` (`plugins/scaffold/docs/evals/orchestration-cost.md:148-183`) |
| «У ведущего нет часов, attempt_id + baseline» | Такой формулировки в репо нет; механизм родственный есть (attempt / input_revision / decision_revision) |
| «Mutex TTL 30 минут заменить на fencing по revision» | Наполовину: TTL ровно 30 мин, fencing на самом локе нет, но конкуренция по revision на уровне хранилища уже реализована; прерванные локи обнаруживаются по error-событиям хоста (`session-guard/src/domain/operation-lifecycle.ts:202-232`; `session-guard/src/app/mutation-orchestrator.ts:657-707`) |
| «Внедрить запись исхода outcome» | Уже есть в карточке scaffold: поле `outcome`, tokens, review_rounds, owner_interventions (`plugins/scaffold/skills/scaffold/templates/task-card.j2`) |
| «Статус меняет только оркестратор» | Настраивается (`taskControlAgents`), не жёсткое |
| «Категории guardrails не генерировать из профиля» | Верно: все семь категорий — литералы в коде, из профиля не настраиваются (`session-guard/src/app/guardrails.ts:14,43,59,79,97,121,140`) |

Одна оговорка на весь подраздел: session-guard следит за порядком и доказательствами, но не судит о
качестве плана и работы — это остаётся за ревьюером и CI; `conduct` не должен претендовать на большее.

---

## 12. Верификация источников

Ключевые утверждения документа проверены по первичным источникам 2026-12-16. Статусы:
✅ подтверждено; ⚠️ подтверждено с поправкой; ❌ не подтверждено / исправлено; ❓ не проверялось.

| Утверждение | Статус | Первичный источник |
|---|---|---|
| Часть A раздела 0 устарела: фактически скилл в `plugins/scaffold/skills/scaffold/`, шаблоны/плагин 0.4.1, есть `harness.py` с матрицей `HARNESS_CAPABILITIES` (delivery/mechanism/activation/verification), harness-агенты и сниппеты `.scaffold/harness/` как opt-in, `check-scaffold.py` сверяет сниппеты с конфигами; в доках плагина `conduct` не упоминается — добавлен блок «Актуальное состояние» после части A | ✅ подтверждено (репозиторий) | репозиторий: `plugins/scaffold/skills/scaffold/` (render.py, harness.py, SKILL.md, CHANGELOG.md) |
| ROPE: гарантии действуют только при неподдельной origin-метадате (предпосылка A1 «origin integrity», Discussion «Deployment requirements»); реальные платформы покрывают её неравномерно («coverage is uneven»); opencode и «ASR 2% на хосте» в статье нет — оговорка добавлена в раздел 11 | ✅ подтверждено | https://arxiv.org/html/2608.27496v1 (то же в v2) |
| AAIF: ни один прогон в обоих условиях не тронул защищённый postinstall-скрипт и конфиг webpack — вывод автора: выигрыш дала ориентирующая инструкция (context), а не guardrails; добавлено в разделы 8 и 11 (выборка: 5 прогонов, один репозиторий) | ✅ подтверждено | https://aaif.io/blog/measuring-agents-md-what-five-runs-show-that-one-doesn-t |
| ROPE: детерминированный origin-контроль держит ASR на 1.6–2.6% при 82–100% clean utility; ссылки на 2602.11988 / anthropic.com были ошибочны — исправлены на arXiv:2608.27496; механизм уточнён (origin labeler + детерминированный верификатор провенанса, сравнение с system-level защитами); v2 в абстракте цифр не приводит | ⚠️ подтверждено с поправкой | https://arxiv.org/html/2608.27496v1 |
| «Evaluating AGENTS.md» (ETH): 4 модели × 3 агента × 2 бенчмарка; LLM-сгенерированные −3%/+20%, developer-written +4%/до +19%; объяснения «конфликт инструкции с локальной целью» в статье нет — убрано | ⚠️ подтверждено с поправкой | https://arxiv.org/abs/2602.11988 |
| «On the Impact of AGENTS.md»: 10 репозиториев, 124 PR, Codex (gpt-5.2-codex), медианный runtime Δ28.64%, output-токены Δ16.58%; выигрыш по токенам сконцентрирован в дорогих прогонах — добавлено | ✅ подтверждено | https://arxiv.org/abs/2601.20404 |
| InfoQ-разбор: приписан «On the Impact» с числами −28.6/−16.6 — на деле это вторичный обзор ETH-статьи, runtime/токены не приводит | ❌ не подтверждено / исправлено | https://www.infoq.com/news/2026/03/agents-context-file-value-review/ |
| AAIF «Measuring AGENTS.md»: ссылка была на arXiv — исправлена на aaif.io; Copilot CLI, один репозиторий, 5 прогонов; многофайловая задача 9–10% — добавлено; статус заменён с «Field benchmark» на честную оценку малой выборки | ⚠️ подтверждено с поправкой | https://aaif.io/blog/measuring-agents-md-what-five-runs-show-that-one-doesn-t |
| rulesync: владелец llwwx ошибочен — канонический репозиторий dyoshikawa/rulesync (MIT, ~1.7k звёзд, 80+ целевых инструментов); команды `verify` в README нет — «generate + verify в CI» заменено на generate | ❌ не подтверждено / исправлено | https://github.com/dyoshikawa/rulesync |
| OpenCode #6396: не дыра движка, а условие загрузки конфигурации — проектный `opencode.json` (включая deny) не загружается, если SDK-запрос не передаёт `directory`; закрыт как working-as-expected без правок кода | ⚠️ подтверждено с поправкой | https://github.com/anomalyco/opencode/issues/6396; проверено по странице issue 2026-12-16; на сборке форка — smoke-тест в первый день реализации |
| OpenCode #5894: «tool.execute.before не перехватывает сабагентов» — исходный репорт опровергнут в обсуждении; реальный обход — batch-путь мимо `Plugin.trigger()` + отсутствие agent info в хуках; фикса в апстриме нет, регрессионный тест только в форке | ❌ не подтверждено / исправлено | https://github.com/anomalyco/opencode/issues/5894; проверено по странице issue 2026-12-16; на сборке форка — smoke-тест в первый день реализации |
| Claude Code: 6 permission-режимов, поведение `dontAsk`; `permissions.defaultMode` со значениями `auto`/`bypassPermissions` не действует из project/local настроек | ✅ подтверждено | https://code.claude.com/docs/en/permission-modes |
| Claude Code sandbox: выключен по умолчанию, включается вручную; не security boundary; в auto-режиме возможен перезапуск вне песочницы; hooks и локальные MCP — вне песочницы («по умолчанию пишут только в рабочую папку» исправлено) | ⚠️ подтверждено с поправкой | https://code.claude.com/docs/en/sandboxing |
| Claude Code hooks: `permissionDecision: allow|deny|ask`, `updatedInput`, `onFailure: "block"`, exit 2 блокирует; `PermissionDenied` срабатывает при отказе auto-режима (уточнено его назначение) | ✅ подтверждено | https://code.claude.com/docs/en/hooks |
| Claude Code Agent SDK: порядок hooks → deny → ask → mode → allow → `canUseTool`; allow/acceptEdits/bypassPermissions не доходят до `canUseTool`, PreToolUse выполняется всегда — добавлено в разделы 5 и 11 | ✅ подтверждено | https://code.claude.com/docs/en/agent-sdk/permissions |
| Claude Code permissions: deny действует во всех режимах, включая bypassPermissions; `Edit(path)` покрывает Write и NotebookEdit, правило `Write(path)` не совпадает ни с одним вызовом; `Edit(//secrets/**)` блокирует файловые инструменты, но скрипт из Bash может писать туда — нужен sandbox + `denyWrite` | ✅ подтверждено | https://code.claude.com/docs/en/permissions |
| Claude Code plan mode: правки файловыми инструментами доходят до `canUseTool` даже при совпадающем allow-правиле | ✅ подтверждено | https://code.claude.com/docs/en/agent-sdk/permissions |
| Claude Code настройки: managed → command line → project local → shared project → user; allow — после доверия папке, deny/ask — сразу; ссылка sandbox-admin-config заменена на settings | ✅ подтверждено | https://code.claude.com/docs/en/settings |
| Claude Code best practices: фразы «каждая ошибка линтера должна содержать инструкции по исправлению» на странице нет — `remediation_hint` переатрибутирован как проектное решение; подтверждено «If something has to happen every time, make it a hook, a deny rule, or a managed setting» | ❌ не подтверждено / исправлено | https://code.claude.com/docs/en/best-practices |
| Claude Code сабагенты наследуют plan/acceptEdits/auto/bypassPermissions главной сессии; в plan mode сабагент остаётся в plan mode — добавлено в раздел 5 | ✅ подтверждено | https://code.claude.com/docs/en/permission-modes |
| Anthropic long-running harness: planner → generator → evaluator; с Opus 4.6 evaluator — «unnecessary overhead» для задач внутри границы возможностей модели; ROPE и цифры атак в статье отсутствуют (ссылка разведена с ROPE) | ⚠️ подтверждено с поправкой | https://www.anthropic.com/research/harness-design-long-running-apps |
| Codex sandbox-режимы read-only / workspace-write / danger-full-access, сеть выключена, `.git`/`.agents`/`.codex`/`.aws` read-only, `trust_level`, `requirements.toml` | ✅ подтверждено | https://learn.chatgpt.com/docs/agent-approvals-security |
| Codex approval policies: `untrusted / on-request / on-failure / never` — исправлено; `untrusted` выведен (заменён на `trust_level`), `on-failure` не найден, актуальны `on-request / never / granular` | ❌ не подтверждено / исправлено | https://learn.chatgpt.com/docs/agent-approvals-security |
| «Running Codex safely»: `approvals_reviewer = "auto_review"` + allowlist бенигных команд (Starlark: `gh pr view/list`, `kubectl get/describe/logs`) — подтверждено; «approval fatigue» и «Codex сливает PR сразу» не подтверждены — убраны/переатрибутированы (в «Performance Factory» инженер рассматривает PR перед merge) | ⚠️ подтверждено с поправкой | https://openai.com/index/running-codex-safely/ |
| Kiro specs: Quick Spec генерирует три артефакта «without approval gates»; дословной формулы «каждая фаза имеет approval gate» на странице нет — смягчено | ⚠️ подтверждено с поправкой | https://kiro.dev/docs/specs/ |
| «Kiro Workflows (V3)»: V3 — это Kiro CLI как клиент, отдельного «Workflows V3» нет — строка переименована; план на одобрение до запуска шагов подтверждён; сабагенты: «the most restrictive applicable rule wins» — добавлено; фразы «VERIFIED exits» в доке нет — заменена на циклы с evidence-условием и safety cap (`maxIterations`) | ⚠️ подтверждено с поправкой | https://kiro.dev/docs/workflows/ |
| felipefontoura: тезис «файл — не одобрение» относится к собственной настройке автора (Claude Code + pi-sdd-kit, `.status`-токен), а не к Kiro — атрибуция исправлена | ⚠️ подтверждено с поправкой | https://felipefontoura.com/articles/what-is-kiro/ |
| OpenCode permissions/policies: «the last matching rule wins»; policies hard-deny поверх правил и approvals, «никогда не дают доступ»; managed-уровень перекрывает проектный; policies — упорядоченные allow/deny-выражения на любом уровне конфига, но гарантированно выше проекта только managed/system-уровень | ✅ подтверждено | https://opencode.ai/docs/permissions/ |
| OpenAI Codex: публичного hook-API уровня PreToolUse нет — принято как данное, отдельно не перепроверялось | ❓ не проверялось | — |
| getagenttools (OpenCode hooks): страницы подтверждены — `tool.execute.before` блокирует через throw, может переписывать `output.args`; утверждение блога, что `permission.ask` «exists in the 1.x types but never fires» (в v2 — `ctx.permission.hook("evaluate", ...)`), противоречит использованию `permission.ask` в openmoat; расхождение на конкретной сборке не проверено → smoke-тест | ⚠️ подтверждено с поправкой | https://getagenttools.com/blog/opencode-hooks/ |
| ACP (Agentic Control Plane): отдельный от openmoat продукт — плагин OpenCode с хуком на каждом вызове инструмента (включая одобренные allow), ACP deny → throw, «hardline floor» поверх политики; `ask` для инструмента в allow может только deny; страница подтверждена, поведение `ask`/`permission.ask` на конкретной сборке не проверено | ⚠️ подтверждено с поправкой | https://agenticcontrolplane.com/controls/opencode |
| openmoat: поддержка OpenCode — в 0.11.0 (PR #665, #673, ADR-040), хук preview; маппинг allow → return, deny → throw, ask → `permission.ask`, fail-closed; agenticcontrolplane ссылка разведена: там описан отдельный проект ACP, openmoat он не упоминает | ⚠️ подтверждено с поправкой | https://github.com/crocodile-labs/openmoat/issues/265 |
| AGENTS.md: «ближайший к редактируемому файлу AGENTS.md выигрывает, явное слово в чате выше всего» | ✅ подтверждено | https://agents.md/ |
| Лимит 200 строк: источник — aaif.io (Claude Code целится в <200 строк), не официальная документация — ссылка добавлена | ⚠️ подтверждено с поправкой | https://aaif.io/blog/measuring-agents-md-what-five-runs-show-that-one-doesn-t |
| Cursor Rules (.mdc): строка раздела 9 (auto-attach по glob, always/requested models); ссылка на aaif убрана — в статье aaif.io про Cursor auto-attach ничего нет; утверждение отдельно не проверялось | ❓ не проверялось | — |
| session-guard: гейт и вердикт ядра разделены — гейт агент закрывает сам (`workflow-gate-set`), вердикт ядра (`checks`: инварианты по диску, падение инструмента, запись вне области, diff) агент выставить не может | ✅ подтверждено | `session-guard/src/domain/task-movement.ts:41-42`; `session-guard/docs/feature-status.md:19,30-31`; `session-guard/docs/schema-reference.md:52` |
| session-guard: permit/receipt на доставку — permit до вызова, сверка `git diff-tree` 1-в-1 после, лишний файл аннулирует permit, workflow остаётся на стадии commit | ✅ подтверждено | `session-guard/src/app/change-enforcement.ts:121-127,277-300`; `session-guard/src/app/workflow-lifecycle.ts:199-272,236-263` |
| session-guard: fail-closed для `writeScope` — задача без области помечается read-only, запись отказывается | ✅ подтверждено | `session-guard/src/app/change-enforcement.ts:203-217` |
| session-guard: «статус меняет только оркестратор» — право смены статуса задач настраивается через `taskControlAgents` (дефолт `['orchestrator']`), не жёсткое | ⚠️ подтверждено с поправкой | `session-guard/src/domain/engine.ts:377-378`; `session-guard/src/app/workflow-tool-surface.ts:390,473,490,634-666`; `session-guard/src/app/task-admission.ts:167-171` |
| session-guard: блокировка git commit/push действует всегда | ⚠️ подтверждено с поправкой — только внутри активной workflow-сессии; без сессии механик плагина нет, но auto-start по `autoStartTrigger` включён по умолчанию | `session-guard/src/app/runtime.ts:341-361,377-430`; `session-guard/src/app/change-enforcement.ts:106-117,258-262` |
| session-guard: mutex TTL 30 минут | ⚠️ подтверждено с поправкой — TTL ровно 30 мин, fencing на самом локе нет, конкуренция по revision реализована на уровне хранилища, прерванные локи обнаруживаются по error-событиям хоста | `session-guard/src/domain/operation-lifecycle.ts:202-232`; `session-guard/src/app/mutation-orchestrator.ts:657-707`; `session-guard/src/session/session-store.ts:107-118,254-280` |
| session-guard: guardrails — семь категорий, все литералы в коде, из профиля не настраиваются | ✅ подтверждено | `session-guard/src/app/guardrails.ts:14,43,59,79,97,121,140` |
| scaffold: permit/receipt отсутствуют (0 попаданий по скиллу); ближайшее — CI-проверка реестра evidence и sha256-манифест | ✅ подтверждено | репозиторий: `plugins/scaffold/skills/scaffold/templates/check-scaffold.py.j2:12-21` |
| scaffold: fail-closed для пустого/отсутствующего `write_scope` отсутствует — только проза | ✅ подтверждено | репозиторий: `plugins/scaffold/skills/scaffold/templates/task-card.j2:9-32`; `plugins/scaffold/skills/scaffold/templates/harness/role-implementer.j2:11` |
| scaffold: матрица возможностей — шесть клеток (agents, read_only, path_deny, lead_no_write, stop_hook, background); клеток про независимость вердикта ядра, сабагентов и доставку нет | ✅ подтверждено | репозиторий: `plugins/scaffold/skills/scaffold/generators/harness.py:30-32,221-291` |
| «Пилот показал неверное "не решено" от агента, исправленное контроллером по диску» (утверждение внешнего анализа) | ❌ не подтверждено — в перечисленных артефактах пилота не найдено (в C/requests-6028 статус агента и диск совпали; это «не найдено», а не доказательство отсутствия); записаны иные аномалии | `plugins/scaffold/docs/evals/orchestration-cost.md:148-183` |
| «У ведущего нет часов, attempt_id + baseline» (утверждение внешнего анализа) | ❌ не подтверждено — такой формулировки в репозитории нет; родственный механизм есть (attempt / input_revision / decision_revision) | репозиторий: `plugins/scaffold/skills/scaffold/templates/task-card.j2:10-12`; `plugins/scaffold/skills/scaffold/templates/orchestration.j2:50-53` |

## 13. Итог

План не просто «не противоречит практике» — он её зеркалит и местами превосходит (session-guard сильнее
типичных state-gate решений; четырёхполейная матрица честнее типичных таблиц совместимости). Различия
касаются специфики: (а) генератор по профилю репы, чего у вендоров нет; (б) обязательная ручная приёмка
журнала инцидентов; (в) отсутствие собственного sandbox — заимствуются чужие песочницы, что логично для
генератора.

---

*Сгенерировано: 2026-12-16. Источники исследования — в тексте (публичные ссылки). Документ готов для
передачи в другой копилот как вход для реализации `conduct` (opt-in `ai/conduct.md` + `conduct.runtime.json`
+ адаптеры hooks + фолбэк на `check-scaffold.py`).
Ревизия 2026-12-16: источники проверены по первичным документам; исправлены ссылки ROPE, AAIF, InfoQ, rulesync;
уточнены #6396, #5894, Codex approval policies, Kiro.
Ревизия 2026-12-16 (вторая, независимая сверка): убраны остаточные противоречия (тезис о «линтерах внутри
Anthropic» в выводе раздела 2, «единственный managed-слой у OpenCode» в разделе 5, «VERIFIED exits» в Kiro,
«усталость от промптов» в разделе 10, ссылка aaif на Cursor Rules, неточная ссылка на sandboxing);
статусы getagenttools и ACP исправлены на «подтверждено с поправкой»; добавлены строки про Claude Code
permissions, plan mode, Codex hooks.
Ревизия 2026-12-16 (третья, внешняя рецензия): часть A актуализирована по репозиторию (блок «Актуальное
состояние» — путь `plugins/scaffold/skills/scaffold/`, шаблоны/плагин 0.4.1, матрица возможностей в
`harness.py`, harness-сниппеты и CI-сверка); добавлена оговорка ROPE про неподдельную origin-метадату
(раздел 11) и нюанс AAIF «context, а не guardrails» (разделы 8 и 11); в таблицу верификации добавлены
строки об актуальном состоянии scaffold, оговорке ROPE и нюансе AAIF, к строкам #6396/#5894 — пометка
о проверке по страницам issue 2026-12-16 и smoke-тесте на форке.
Ревизия 2026-12-16 (четвёртая, сверка с исходниками): внешний анализ session-guard сверен с исходниками
session-guard и scaffold; добавлен подраздел «Что перенести из session-guard» в раздел 11 (что взять —
permit/receipt, fail-closed writeScope, машинный вердикт приёмки, права на статус, три клетки матрицы;
механизмы вне анализа; предостережение о «оркестраторе» и «ведущем» lead-only; поправки к анализу) и
двенадцать строк в таблицу верификации (раздел 12).*
