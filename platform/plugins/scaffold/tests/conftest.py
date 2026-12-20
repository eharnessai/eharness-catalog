"""Pytest bootstrap for scaffold generator tests.

Run from the skill root: ``python3 -m pytest`` (no pyproject in the
catalog repo, system python3). Puts the skill root on sys.path so
``generators.*`` imports resolve.
"""

import json
import re
import sys
from pathlib import Path

import pytest
import yaml

SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from generators.enforce import render_check_script  # noqa: E402
from generators.manifest import write_manifest  # noqa: E402
from generators.paths import CHECK_SCRIPT_NAME  # noqa: E402
from generators.profile_loader import save_profile  # noqa: E402
from generators.render import TEMPLATE_VERSION, render_all  # noqa: E402

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

# Adapter version stamped into client manifests built by the shared helper
# below (plan Global Constraint: one literal for every test-built manifest —
# "0.0.0-test"; import it, never shadow it with a local assignment).
ADAPTER_VERSION = "0.0.0-test"


@pytest.fixture()
def minimal_profile() -> dict:
    """Minimal valid profile per scaffold.profile.schema.yaml (adopt mode,
    recommended docs layout, no opt-ins) — the golden-render fixture."""
    return _minimal_profile_dict()


def _minimal_profile_dict() -> dict:
    return yaml.safe_load(
        (FIXTURES_DIR / "scaffold.profile.minimal.yaml").read_text(encoding="utf-8")
    )


def build_profile_with(**conventions: object) -> dict:
    """Valid minimal profile with conventions overrides applied.

    Plain helper (not a fixture) so tests can build a fresh profile inline,
    e.g. ``build_profile_with(contracts_map="generate")`` — the same pattern
    test_single_source.py uses by dict-spreading minimal_profile.
    """
    profile = _minimal_profile_dict()
    profile["conventions"] = {**profile["conventions"], **conventions}
    return profile


def _fenced_json(text: str) -> list[dict]:
    """JSON objects parsed from every ```json fenced block of a snippet
    (Task 11; T/test_enforce_snippets.py, task 13, reuses this)."""
    blocks = re.findall(r"```json\n(.*?)```", text, re.S)
    return [json.loads(block) for block in blocks]


def _with_machine_deny(profile, path="vendor"):
    p = dict(profile, harnesses=["claude-code", "opencode", "kilo"])
    p["forbidden_zones"] = [{"path": path, "rule": "do-not-edit", "machine_deny": True}]
    return p


def with_lead_only(profile: dict, **overrides: object) -> dict:
    """Valid profile with a default lead-only ``orchestration`` section.

    Returns a copy: adds "orchestration" to ``targets`` (suppressed when
    ``targets_without_orchestration=True`` is passed among the overrides,
    for testing the allOf gate) and sets
    ``orchestration = {"mode": "lead-only",
    "roles": ["docs-reader", "implementer", "reviewer"], ...}`` merged with
    ``summary_lines`` / ``execution`` / ``models`` from the overrides.
    Top-level ``mode`` and ``roles`` overrides land inside orchestration;
    ``harnesses`` / ``harness_enforcement`` / ``readiness`` replace the
    top-level profile keys.
    """
    p = dict(profile)
    overrides = dict(overrides)
    if not overrides.pop("targets_without_orchestration", False):
        p["targets"] = [*(p.get("targets") or []), "orchestration"]
    orchestration: dict = {"mode": "lead-only",
                           "roles": ["docs-reader", "implementer", "reviewer"]}
    for key in ("summary_lines", "execution", "models"):
        if key in overrides:
            orchestration[key] = overrides.pop(key)
    for key in ("mode", "roles"):
        if key in overrides:
            orchestration[key] = overrides.pop(key)
    p["orchestration"] = orchestration
    for key in ("harnesses", "harness_enforcement", "readiness"):
        if key in overrides:
            p[key] = overrides.pop(key)
    return p


def client_repo(tmp_path, profile: dict):
    """A green tmp client repo (moved here from test_enforce.py so the
    harness-agents update test builds the repo the same way): profile saved,
    render + check script, manifest written LAST, exactly as the init
    orchestration does. Returns (root, rendered) — root is a Path."""
    root = tmp_path / "client"
    root.mkdir()
    save_profile(profile, str(root))
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    rendered[CHECK_SCRIPT_NAME] = render_check_script(TEMPLATE_VERSION)
    write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    return root, rendered


def drop_manifest_entry(root, rel: str) -> None:
    """Retire by hand: drop one entry from the manifest while the file
    stays on disk — exactly what ``update`` does when a target leaves the
    profile (conduct retire; spec §13). Used by the retired-IR tests."""
    manifest = root / ".scaffold/scaffold.manifest.yaml"
    kept: list[str] = []
    skipping = False
    for line in manifest.read_text(encoding="utf-8").splitlines(keepends=True):
        if line.lstrip().startswith("- path:"):
            skipping = rel in line
        if not skipping:
            kept.append(line)
    manifest.write_text("".join(kept), encoding="utf-8")
