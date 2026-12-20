# scaffold — OpenCode install

From this plugin directory (the catalog checkout):

    ./install.sh --runtime opencode

Links `skills/scaffold` to `~/.config/opencode/skill/scaffold`.
Options: `--copy` for a copy instead of a symlink, `--force` to replace a
foreign directory. Re-running is safe; an existing link made by this
installer is just refreshed.

## Verify the skill is visible

    ls ~/.config/opencode/skill/scaffold/SKILL.md

OpenCode indexes skills at startup — restart the session and check that the
`scaffold` skill appears (ask it to scaffold something, or list its
description in the skill picker).
