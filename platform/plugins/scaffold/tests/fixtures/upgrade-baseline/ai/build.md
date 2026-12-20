<!-- scaffold: generated v0.1.0 from build.j2; ручные правки обнаруживаются на update -->
<!-- single-source: этот файл — источник по build/lint/generation commands and generated-code policy;
     сюда НЕ писать: таксономию тестов (-> ai/testing.md) -->
# Build — minimal-client

Build/lint/generation. Точные команды — здесь, короткая выжимка в корневом
`AGENTS.md`.

| Action | Command |
|---|---|
| build | `go build ./...` |
| lint | `go vet ./...` |

Сгенерированное руками не править — регенерировать штатной командой; ручная
правка допустима, только если генератор не умеет нужного, и с объяснением
причины.
