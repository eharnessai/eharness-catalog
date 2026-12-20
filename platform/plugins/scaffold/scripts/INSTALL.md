# scaffold — установка и пакет

Скил живёт в плагине `plugins/scaffold/` (манифесты `.claude-plugin/`,
инструкции рантаймов `.dsh/`, `.kilo/`, `.opencode/` — в корне плагина).
Основной канал — установка плагином по рантаймам (ниже); этот файл
описывает также нейтральный пакет для ручной установки в репу клиента
(`.agents/skills/scaffold/`).

## Установка по рантаймам

Из корня плагина (`plugins/scaffold/`):

    ./install.sh --runtime <claude-code|opencode|kilo|dsh|all>

- `claude-code` — подключает каталог плагина как marketplace и ставит
  плагин scaffold;
- `opencode` — линкует скил в `~/.config/opencode/skill`;
- `kilo` — линкует в `~/.agents/skills` и регистрирует путь в
  `kilo.jsonc` через `scripts/kilo_paths.py` (строгий JSON; конфиг с
  комментариями не переписывается — печатается сниппет для ручной
  вставки);
- `dsh` — линкует в `~/.agents/skills` (dsh читает `.agents/skills`
  проекта).

Повторный запуск безопасен: симлинки обновляются вместе с `git pull`;
`--copy` — копия вместо симлинков, `--force` — заменить чужой каталог.

## Сборка нейтрального пакета

Из корня плагина (`plugins/scaffold/`):

    python3 scripts/package.py            # dist/scaffold.tar.gz + manifest
    python3 scripts/package.py --check    # структурные проверки без сборки

Выход (gitignored, в `dist/`):

- `scaffold.tar.gz` — нейтральный layout `scaffold/…` (корень — имя скила,
  не вендорский путь);
- `scaffold.manifest.json` — sha256 архива и каждого члена.

Детерминированно: при фиксированном `SOURCE_DATE_EPOCH` две сборки одного
дерева байт-в-байт одинаковы. `SOURCE_DATE_EPOCH` задаёт mtimes членов
(по умолчанию 0); mtime gzip-потока всегда 0. Проверяется тестами
(`tests/test_packaging.py`).

## Нейтральная установка в репу клиента

Архив — обычный tar.gz, разворачивается в стандартный layout скилов:

    mkdir -p .agents/skills
    tar -xzf dist/scaffold.tar.gz -C .agents/skills
    # -> .agents/skills/scaffold/SKILL.md (+ analyzers/, generators/,
    #    templates/, scaffold.profile.schema.yaml, MANIFEST.txt)

Если будущий `gh skill` задокументирует обязательный формат пакета или
шаг валидации — адаптируй `scripts/package.py`, не fork'ай layout руками.

## Что входит в пакет

Только канон: `SKILL.md`, `analyzers/`, `generators/`, `templates/`,
`scaffold.profile.schema.yaml` плюс встроенный `MANIFEST.txt` (sha256
каждого файла). Дев-состав (`tests/`) остаётся в репе каталога — архив
дистрибуционный артефакт, ни один установленный валидатор не требует
тестов.

## Требования к рантайму

Рендер (`generators/`) импортирует `jinja2`; внутри агент-харнесса он
гарантированно есть, для голой установки в репу клиента выполните
`pip install jinja2` один раз. `analyzers/`, `generators/inventory.py` и
`scripts/package.py` — stdlib-only: зависимость нужна только для
render/update.
