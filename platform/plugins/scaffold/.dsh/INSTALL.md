# scaffold — dsh install

From this plugin directory (the catalog checkout):

    ./install.sh --runtime dsh

Links `skills/scaffold` to `~/.agents/skills/scaffold`.
Options: `--copy` for a copy instead of a symlink, `--force` to replace a
foreign directory. Re-running is safe.

## Verify the skill is visible

    ls ~/.agents/skills/scaffold/SKILL.md

Restart dsh so it re-scans `~/.agents/skills`, then check that the
`scaffold` skill appears in the session's skill list.
