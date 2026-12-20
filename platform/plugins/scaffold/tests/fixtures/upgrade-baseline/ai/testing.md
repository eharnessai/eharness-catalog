<!-- scaffold: generated v0.1.0 from testing.j2; ручные правки обнаруживаются на update -->
<!-- single-source: этот файл — источник по test taxonomy: minimal relevant checks, full-run policy;
     сюда НЕ писать: команды сборки и генерации (-> ai/build.md) -->
# Testing — minimal-client

Запускай минимальные релевантные проверки: ближайший к изменению тест-набор,
не весь CI. Полный прогон — перед сдачей.

Основная команда: `go test ./...`.
