"""Schema tests for the orchestration profile sections (Task 3).

New optional profile sections (orchestration, harnesses,
harness_enforcement, machine_deny, session_skills, stack.quality,
stack.commands.arch, conventions.code_navigation / docs_tooling) must be
accepted by scaffold.profile.schema.yaml, keep the old minimal profile
valid, and carry the cross-field allOf rules (lead-only needs the
orchestration target and docs-reader; an enforcement harness must be in
harnesses). Loader-level: mandatory enforcement of a capability whose
delivery on that harness is unsupported is a ProfileError.
"""

from __future__ import annotations

import tempfile

import pytest

from conftest import with_lead_only
from generators.profile_loader import (
    ProfileError,
    _schema_violations,
    load_profile,
    save_profile,
)


def _violations(profile: dict) -> list[str]:
    """Схемные нарушения через jsonschema по SCHEMA_PATH (без записи на диск)."""
    return _schema_violations(profile)


def _load(profile: dict) -> dict:
    """save_profile во временный каталог + load_profile по возвращённому пути."""
    with tempfile.TemporaryDirectory() as tmp_path:
        path = save_profile(profile, str(tmp_path))
        return load_profile(str(path))


def test_old_profile_still_valid(minimal_profile):
    assert _violations(minimal_profile) == []


def test_new_sections_accepted(minimal_profile):
    p = dict(minimal_profile,
             orchestration={"mode": "lead-only", "summary_lines": 30,
                            "roles": ["docs-reader", "implementer", "reviewer"],
                            "execution": {"writers": "sequential", "max_parallel_readers": 3},
                            "models": {}},
             harnesses=["claude-code", "opencode", "kilo", "dsh"],
             harness_enforcement=[{"harness": "claude-code", "capabilities": ["path_deny"]}],
             process={"session_skills": ["my:boot"]})
    p["targets"] = [*p["targets"], "orchestration"]
    p["forbidden_zones"] = [{**p["forbidden_zones"][0], "machine_deny": True}]
    p["stack"] = {**p["stack"], "quality": ["`gofmt` applied"],
                  "commands": {**p["stack"]["commands"], "arch": "go test ./arch/..."}}
    p["conventions"] = {**p["conventions"], "code_navigation": "CodeGraph MCP",
                        "docs_tooling": ["docs-diataxis"]}
    assert _violations(p) == []


@pytest.mark.parametrize("patch", [
    {"harnesses": ["cursor"]},
    {"orchestration": {"mode": "swarm"}},
    {"orchestration": {"summary_lines": 0}},
    {"orchestration": {"roles": ["architect"]}},
])
def test_closed_enums_rejected(minimal_profile, patch):
    assert _violations({**minimal_profile, **patch}) != []


def test_lead_only_requires_orchestration_target_and_docs_reader(minimal_profile):
    p = with_lead_only(minimal_profile)
    assert _violations(p) == []
    assert _violations({**p, "targets": [t for t in p["targets"] if t != "orchestration"]}) != []
    assert _violations({**p, "orchestration": {**p["orchestration"], "roles": ["implementer"]}}) != []


def test_enforcement_of_unsupported_capability_rejected(minimal_profile):
    p = with_lead_only(minimal_profile, harnesses=["kilo"],
                       harness_enforcement=[{"harness": "kilo", "capabilities": ["stop_hook"]}])
    with pytest.raises(ProfileError, match="stop_hook"):
        _load(p)


def test_enforcement_of_prose_capability_rejected(minimal_profile):
    # Task 9: ``prose`` delivery is as unenforceable as ``unsupported`` —
    # dsh's lead_no_write is prose (docs the human applies), so making it
    # mandatory must be rejected at the gate like dsh's path_deny.
    p = with_lead_only(minimal_profile, harnesses=["dsh"],
                       harness_enforcement=[{"harness": "dsh", "capabilities": ["lead_no_write"]}])
    with pytest.raises(ProfileError, match="lead_no_write"):
        _load(p)


def test_enforcement_names_harness_outside_harnesses_rejected(minimal_profile):
    p = with_lead_only(minimal_profile, harnesses=["opencode"],
                       harness_enforcement=[{"harness": "kilo", "capabilities": ["path_deny"]}])
    assert _violations(p) != []


def test_loader_reads_unsupported_capabilities_at_validation_time(
    minimal_profile, monkeypatch
):
    # The loader must call unsupported_capabilities() when it validates, not
    # bind the table once at import: a changed/dynamic table has to be seen.
    # path_deny is supported on opencode today, so this profile validates.
    import generators.profile_loader as pl

    p = with_lead_only(minimal_profile, harnesses=["opencode"],
                       harness_enforcement=[
                           {"harness": "opencode", "capabilities": ["path_deny"]}])
    assert _violations(p) == []
    _load(p)

    real = pl.unsupported_capabilities()
    monkeypatch.setattr(
        pl, "unsupported_capabilities",
        lambda: {**real, "opencode": real["opencode"] + ("path_deny",)})
    with pytest.raises(ProfileError, match="path_deny"):
        _load(p)
