# scaffold — kilocode install

From this plugin directory (the catalog checkout):

    ./install.sh --runtime kilo

Two steps:

1. Links `skills/scaffold` to `~/.agents/skills/scaffold` (`--copy` /
   `--force` supported).
2. Registers that directory in `~/.config/kilo/kilo.jsonc`
   (`skills.paths`) via `scripts/kilo_paths.py`. Only strict-JSON configs
   are rewritten; a JSONC config (comments, trailing commas) is left
   byte-identical and a manual snippet is printed — the helper exits with
   code 3 and the installer fails loudly with it. A missing kilo.jsonc is
   not an error: the snippet to create it is printed and the installer
   succeeds.

## Verify the skill is visible

    ls ~/.agents/skills/scaffold/SKILL.md
    grep -F ".agents/skills/scaffold" ~/.config/kilo/kilo.jsonc

Restart kilocode so it re-reads kilo.jsonc, then check the `scaffold` skill
shows up in the skill list.
