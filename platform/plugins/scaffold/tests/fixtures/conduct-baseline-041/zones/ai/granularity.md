<!-- scaffold: generated v0.4.1 from granularity.j2; ручные правки обнаруживаются на update -->
<!-- single-source: править профиль (.scaffold/scaffold.profile.yaml) -->
# Task granularity — minimal-client

## Атомарность шага

Шаг отдаётся агенту, когда выполняется всё:

- шаг живёт на одном уровне пирамиды;
- AC шага проверяются без ручных согласований вне репы;
- затронутые файлы — в пределах одной зоны (ai/module-index.md).
