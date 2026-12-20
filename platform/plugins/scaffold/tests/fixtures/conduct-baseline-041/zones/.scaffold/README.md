<!-- scaffold: generated v0.4.1 from readme-map.j2; ручные правки обнаруживаются на update -->
<!-- single-source: править профиль (.scaffold/scaffold.profile.yaml) -->
# Карта одноисточников — minimal-client

.scaffold/harness/claude-code.md: агентские правила (-> AGENTS.md)
AGENTS.md: карту модулей (-> ai/module-index.md); карту документации (-> docs/_index.md); реестр рисков (-> ai/risks.md); декомпозицию задач (-> ai/granularity.md); конвейер (-> ai/workflow.md)
ai/build.md: таксономию тестов (-> ai/testing.md)
ai/evidence.md: статусы утверждений и задач (-> ai/review.md)
ai/granularity.md: владельцев зон и точки согласования (-> ai/owners.md)
ai/module-index.md: карту документации (-> docs/_index.md); владельцев зон и точки согласования (-> ai/owners.md); декомпозицию задач (-> ai/granularity.md); конвейер (-> ai/workflow.md)
ai/owners.md: описания модулей (-> ai/module-index.md)
ai/risks.md: владельцев зон и точки согласования (-> ai/owners.md); неструктурированные находки (-> docs/wiki/todo/risks/)
ai/testing.md: команды сборки и генерации (-> ai/build.md)
ai/workflow.md: команды сборки и генерации (-> ai/build.md); таксономию тестов (-> ai/testing.md)
docs/_index.md: карту модулей (-> ai/module-index.md); команды сборки и генерации (-> ai/build.md)
docs/tasks/task-card.template.md: регламент разработки и ревью (-> ai/review.md); реестр evidence (-> ai/evidence.md)

