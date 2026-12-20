<!-- scaffold: generated v0.1.0 from evidence.j2; ручные правки обнаруживаются на update -->
<!-- single-source: этот файл — источник по evidence registry: claims, input version, handoff; a-proto claims honest statuses;
     сюда НЕ писать: статусы утверждений и задач (-> ai/review.md) -->
# Реестр evidence — minimal-client

Подтверждённые утверждения с проверкой, версией входов и доказательством
(правило: отсутствие evidence = UNVERIFIED, не выдумка и не
обвинение). Записи — неинференцируемые факты: вносятся в профиль (.scaffold/
scaffold.profile.yaml, секция `evidence.claims`), генератор их не выдумывает
и не превращает в исполняемый код.

| ID | Проверка | Ожидание | Факт | Exit | Лог | Статус |
|---|---|---|---|---|---|---|
| _записей нет: evidence появляется после применённой проверки_ |  |  |  |  |  |  |
