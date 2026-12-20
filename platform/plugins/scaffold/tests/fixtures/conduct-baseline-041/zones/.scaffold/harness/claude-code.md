<!-- scaffold: generated v0.4.1 from harness/snippet.j2; ручные правки обнаруживаются на update -->
<!-- single-source: править профиль (.scaffold/scaffold.profile.yaml) -->
## path_deny

Вставить в: `.claude/settings.json`
```json
{"permissions": {"deny": ["Edit(./vendor/**)", "Write(./vendor/**)"]}}
```

## stop_hook

Вставить в: `.claude/settings.json`
```json
{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python3 --version 1>&2 && make test 1>&2 || exit 2"}]}]}}
```

