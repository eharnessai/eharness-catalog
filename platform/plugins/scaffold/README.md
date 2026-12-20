# scaffold — plugin

## What this is

The `scaffold` skill packaged as a self-contained plugin: it generates and
maintains AI-development scaffolding (AGENTS.md, module index, docs map,
contracts map, known-risks) in a client repository from an approved
`scaffold.profile.yaml`. Two human gates are mandatory before any file is
written: profile review and mode choice. Generated content is a proposal
with provenance, never ground truth — only non-inferable facts reach the
always-on files.

Layout:

    .claude-plugin/   plugin.json + marketplace.json (Claude Code packaging)
    skills/scaffold/  the skill itself (SKILL.md, generators/, analyzers/, templates/)
    scripts/          kilo_paths.py (kilo.jsonc registration), package.py
    tests/            pytest suite (run: python3 -m pytest)
    install.sh        per-runtime installer (see below)

Generated files in the client repository (from the approved profile):
`AGENTS.md`, the `ai/*` cards, the docs/contracts maps, the manifest and
the check script under `.scaffold/`, and per-harness agent files plus
paste-ready config snippets — the generator never writes a runtime
config itself. The opt-in `conduct` target adds two generated files:
`ai/conduct.md` (the agent regulation) and
`.scaffold/conduct.runtime.json` (the machine-readable rule source the
`--admit` hook mode and the CI audit read); the hook fragment is pasted
into `.claude/settings.json` by a human, never by the generator.

## Install per runtime

Run from this plugin directory. Default mode is a symlink (`--copy` for a
copy, `--force` to replace a foreign directory); re-running is safe.

| Runtime | Command | Effect |
|---|---|---|
| claude-code | `./install.sh --runtime claude-code` | registers the marketplace and installs `scaffold@scaffold-dev` via the `claude` CLI; manual `/plugin` commands are printed on failure |
| opencode | `./install.sh --runtime opencode` | links the skill into `~/.config/opencode/skill/scaffold` |
| kilo | `./install.sh --runtime kilo` | links into `~/.agents/skills/scaffold`, then registers that path in `~/.config/kilo/kilo.jsonc` (`skills.paths`) |
| dsh | `./install.sh --runtime dsh` | links into `~/.agents/skills/scaffold` |
| all of the above | `./install.sh --runtime all` | runs every runtime in the table |

Runtime-specific notes live in `.opencode/INSTALL.md`, `.kilo/INSTALL.md`
and `.dsh/INSTALL.md` — including how to verify the skill is visible.

For Claude Code without the CLI:

    /plugin marketplace add <this directory>
    /plugin install scaffold@scaffold-dev

## Running init / update

Invoke the `scaffold` skill in the client repository (the skill triggers on
onboarding, scaffolding refresh, or an explicit request). The flow:

1. **init** — the skill analyses the client repo, drafts a
   `scaffold.profile.yaml`, and stops for the first human gate: profile
   review. Nothing is written before the profile is approved.
2. **mode choice** — the second gate picks the mode (generate into the
   repo vs adopt existing files).
3. **update** — re-running the skill on a grown repo refreshes the
   generated scaffolding against the approved profile; drift is reported,
   not silently overwritten.

Rendering needs `jinja2` (present inside agent harnesses; `pip install
jinja2` for a bare client repo). Details: `skills/scaffold/SKILL.md`.
