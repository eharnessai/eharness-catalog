"""Единые пути артефактов скилла в репе клиента (ISSUES #1).

Раньше имена были захардкожены независимо в profile_loader и manifest —
риск расхождения. Все контрольные файлы скилла живут в скрытом каталоге
``.scaffold/`` в корне репы клиента; генерируемый контент (AGENTS.md, ai/)
остаётся там же, где и был.
"""

from __future__ import annotations

SCAFFOLD_DIR = ".scaffold"
PROFILE_NAME = f"{SCAFFOLD_DIR}/scaffold.profile.yaml"
MANIFEST_NAME = f"{SCAFFOLD_DIR}/scaffold.manifest.yaml"
# augment-режим: указатели на сгенерированный слой для ручной вставки в
# рукописный AGENTS.md (ISSUES S-1 — генератор сам вставить не может).
NAV_SNIPPET_NAME = f"{SCAFFOLD_DIR}/navigation-snippet.md"
# Проверочный скрипт CI-пака (T15): генерируется generators/enforce.py,
# живёт рядом с профилем и манифестом; клиент/CI запускает
# ``python3 -I .scaffold/check-scaffold.py``. В манифест попадает как
# обычный generated-файл (update перегенерирует, retire работает).
CHECK_SCRIPT_NAME = f"{SCAFFOLD_DIR}/check-scaffold.py"
# Conduct (opt-in target): машинный источник правил агента — IR, который
# строит generators/conduct.py и рендерит conduct-runtime.j2; хук
# (check-scaffold.py --admit) и CI-аудит читают его с диска.
CONDUCT_IR_NAME = f"{SCAFFOLD_DIR}/conduct.runtime.json"
# Компактный слой (task): single-source карта «файл → источник → сюда не
# писать» из тел генератов перенесена в один карт-файл. Он НЕ ссылается из
# always-on AGENTS.md (Navigation его не упоминает) — это справочник для
# человека/агента, не стартовый контекст. Рендерится только если есть хоть
# одна запись карты; участвует в манифесте/update/retire как обычный файл.
SCAFFOLD_README_NAME = f"{SCAFFOLD_DIR}/README.md"
# Adopt-handover (потеря клиентских правил): текст рукописного AGENTS.md
# перед заменой write_manifest сохраняет в снапшот сам, до первой записи.
# Снапшот никогда не перезаписывается и в манифест не входит — это архив
# для сверки preserved-правил, не generated-файл.
PRESERVED_SNAPSHOT_NAME = f"{SCAFFOLD_DIR}/preserved/AGENTS.orig.md"
# Артефакты init-схемы до .scaffold/ (ISSUES S-7) — в корне им не место.
LEGACY_ARTIFACTS = ("scaffold.manifest.yaml", "scaffold.profile.yaml")
