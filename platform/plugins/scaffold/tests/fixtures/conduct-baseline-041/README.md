# Regression baseline — 0.4.1 render without `conduct`

Recorded output of the committed 0.4.1 code for the two no-conduct
profiles of `tests/test_conduct_regression.py`. Read by that test only;
do not edit by hand — re-record with the script below if the baseline
must move.

- Commit: `44cb19c` (the last 0.4.1 commit; `TEMPLATE_VERSION = "0.4.1"`).
- Profiles (both WITHOUT `conduct` in `targets`):
  - `minimal/` — the minimal profile dict of `tests/conftest.py`
    (`_minimal_profile_dict()`, i.e. `tests/fixtures/scaffold.profile.minimal.yaml`);
  - `zones/` — the same with a `machine_deny` zone `vendor`
    (`conftest._with_machine_deny`), `harnesses: ["claude-code"]` and
    `stack.commands` = `DEFAULT_COMMANDS` of `tests/test_enforce_snippets.py`.
- Render: old `generators.render.render_all(profile, {}, "0.4.1")` plus the
  old `generators.enforce.render_check_script("0.4.1")` under
  `.scaffold/check-scaffold.py`.

Recording (from the catalog repo root; the export goes to /tmp, never
into the repository — no stash, no checkout, no worktree):

    mkdir -p /tmp/sc-baseline-041
    git archive 44cb19c plugins/scaffold | tar -x -C /tmp/sc-baseline-041
    python3 /tmp/sc-baseline-041/gen_baseline.py \
      plugins/scaffold/tests/fixtures/conduct-baseline-041

`gen_baseline.py` was a one-shot script kept next to the export in /tmp;
its whole content is the three imports of the OLD code plus the two
profile dicts above and one `render_all` per profile — everything it
wrote is this directory.

Expected differences against a fresh render (the only ones the test
normalises): the marker version in every file (`v0.4.1` → `v0.5.0`); in
`zones/.scaffold/harness/claude-code.md` the removed `Write(./vendor/**)`
entry; in `.scaffold/check-scaffold.py` the conduct additions of Tasks 4–5
(`--admit` mode, `check_conduct` audit, new constants) with the pinned
docstring rewraps of `test_check_script_delta_is_conduct_only`.
