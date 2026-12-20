<!-- scaffold: generated v0.1.0 from review.j2; ручные правки обнаруживаются на update -->
<!-- single-source: этот файл — источник по process and review: closure, TDD, levels, statuses, delegation, security;
     сюда НЕ писать: конвейер (-> ai/workflow.md); реестр evidence (-> ai/evidence.md) -->
# Процесс разработки и ревью — minimal-client

Каркас регламента: строки заполняет команда через профиль (.scaffold/scaffold.profile.yaml,
секции `process`, `review`, `escalation`, `security`), генератор регламент не
выдумывает. Пустая секция — значит, правило не принято в репе, и генератор
его не подставляет. Правки вносятся в профиль, не в этот файл — иначе update
поймает конфликт.
