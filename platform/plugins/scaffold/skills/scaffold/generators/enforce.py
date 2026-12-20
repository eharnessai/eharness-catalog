"""CI enforcement pack (T15): client-side check script + CI job snippet.

``render_check_script`` renders ``.scaffold/check-scaffold.py`` — a
stdlib-only script the client (or its CI) runs as
``python3 -I .scaffold/check-scaffold.py`` from the repo root. It verifies
the generated layer: navigation links resolve, profile commands resolve
(binaries in PATH or Makefile targets), and every manifest file's sha256
matches its recorded hash (mismatch = manual edit, reported, not a
conflict — only ``update`` arbitrates those). The script reads the profile
and the manifest from their canonical paths at run time — nothing
profile-specific is baked in beyond those paths, so the template stays
byte-stable across profiles and re-renders are deterministic.

The script enters the manifest like any other generated file: the
orchestrator adds :func:`render_check_script` output under
``paths.CHECK_SCRIPT_NAME`` to the ``rendered`` dict it hands to
``write_manifest``/``update`` — update then regenerates it, and retire
covers it (manifest.py maps the path back to the template column).

``ci_job_snippet`` is report-only: a platform-neutral CI job stub
(GitHub Actions as the sample) handed to the human in the init report —
never written into the client repo; where to wire the check is the
client's decision.
"""

from __future__ import annotations

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jinja2.exceptions import UndefinedError

from generators.harness import CAPABILITIES, CONFIG_PATH, HARNESS_CAPABILITIES, SNIPPET_DIR
from generators.paths import (
    CHECK_SCRIPT_NAME,
    MANIFEST_NAME,
    NAV_SNIPPET_NAME,
    PROFILE_NAME,
)
from generators.render import (
    AGENTS_MD_PATH,
    TEMPLATES_DIR,
    RenderError,
    apply_json_policy,
    with_single_source_header,
)

CHECK_SCRIPT_TEMPLATE = "check-scaffold.py.j2"

# Conduct capabilities that render a snippet fragment WITH their own
# heading (spec §7.2) — baked into the check script so its snippet check
# knows which fragments carry conduct delivery. kernel_verdict and
# subagent_scope ride inside the stage_gates fragment and render no
# heading of their own, so they are deliberately absent: membership here
# is never a requirement by itself (mandatory-ness still comes from the
# profile's harness_enforcement).
CONDUCT_SNIPPET_CAPABILITIES: dict[str, list[str]] = {
    "claude-code": ["stage_gates"],
}


def snippet_capabilities_map() -> dict[str, list[str]]:
    """Capabilities that may appear in a harness snippet, per harness.

    Same gate as the snippet renderer: delivery ``snippet`` per the
    capability table, plus opencode's ``lead_no_write`` exception (the
    lead is SELECTED through opencode's own config). The renderer's output
    is a subset of this map (a snippet cell whose data gate fails — e.g.
    claude-code's conduct cells without the opt-in — renders no heading),
    and the declared-mandatory capabilities always are, so baking the map
    into the check script stays sound: ``check_snippets`` knows which
    declared-mandatory capabilities belong to the snippet — the script
    never imports the skill's package.
    """
    out: dict[str, list[str]] = {}
    for harness, table in HARNESS_CAPABILITIES.items():
        caps = [
            cap for cap in CAPABILITIES if table[cap]["delivery"] == "snippet"
        ]
        if harness == "opencode" and "lead_no_write" not in caps:
            caps.append("lead_no_write")
        out[harness] = caps
    return out


def render_check_script(template_version: str) -> str:
    """Render the client-side check script (marker on line 1, single-source
    header as python comments on line 2 — :func:`header_for` .py branch).

    Only the canonical .scaffold/ paths (paths.py) and the template version
    vary; all check logic and every other path is derived at run time from
    ``__file__``. Raises RenderError on an undefined template variable.
    """
    env = Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        undefined=StrictUndefined,
        autoescape=False,  # python source, not HTML
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    apply_json_policy(env)
    try:
        content = env.get_template(CHECK_SCRIPT_TEMPLATE).render(
            scaffold_version=template_version,
            check_script_path=CHECK_SCRIPT_NAME,
            agents_md_path=AGENTS_MD_PATH,
            profile_path=PROFILE_NAME,
            manifest_path=MANIFEST_NAME,
            nav_snippet_path=NAV_SNIPPET_NAME,
            config_path_map=CONFIG_PATH,
            snippet_dir=SNIPPET_DIR,
            snippet_capabilities_map=snippet_capabilities_map(),
            conduct_snippet_capabilities=CONDUCT_SNIPPET_CAPABILITIES,
        )
    except UndefinedError as exc:
        raise RenderError(
            f"{CHECK_SCRIPT_TEMPLATE} (would write {CHECK_SCRIPT_NAME}): "
            f"template variable missing: {exc.message}"
        ) from exc
    return with_single_source_header(content, CHECK_SCRIPT_NAME)


def ci_job_snippet() -> str:
    """CI job stub for the init report (NOT written to the client repo).

    GitHub Actions as the concrete sample plus an explicit "adapt" note:
    the only platform-specific part is the job wrapper, the check itself
    is one stdlib-only command. The human decides where it runs.
    """
    return """\
# Заготовка CI-джобы (GitHub Actions как образец) — адаптируй под свою
# платформу (GitLab CI, CircleCI и т.п.): суть одна — запустить
# `python3 -I .scaffold/check-scaffold.py` из корня репы; ненулевой
# exit code должен ломать пайплайн.
name: scaffold-check
on: [push, pull_request]

jobs:
  scaffold-check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: python3 -I .scaffold/check-scaffold.py
"""
