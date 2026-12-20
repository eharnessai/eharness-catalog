"""Golden tests for module-index «Куда добавлять новое» and the owners
autonomy-boundaries section (T26).

``modules[].add_new_to`` renders as a fixed last column — the header row is
stable whether or not any module fills the field (empty = «—», not a
conditional table). The owners section is a static methodology frame: no
client-specific boundaries are invented in prose.
"""

from pathlib import Path

import yaml
from jsonschema import Draft7Validator

from generators.render import TEMPLATE_VERSION, render_all

SKILL_ROOT = Path(__file__).resolve().parent.parent / "skills" / "scaffold"
MODULE_INDEX_PATH = "ai/module-index.md"
OWNERS_PATH = "ai/owners.md"

ADD_NEW_TO = "svc/api/internal"


def _render(profile: dict, path: str) -> str:
    return render_all(profile, {}, TEMPLATE_VERSION)[path]


def _profile_with_add_new_to(minimal_profile: dict, value: str | None) -> dict:
    module = {**minimal_profile["modules"][0]}
    if value is not None:
        module["add_new_to"] = value
    return {**minimal_profile, "modules": [module]}


def test_add_new_to_passes_schema(minimal_profile: dict) -> None:
    """modules[].add_new_to (string, minLength 1) validates; the minimal
    fixture without the field stays valid too."""
    schema = yaml.safe_load(
        (SKILL_ROOT / "scaffold.profile.schema.yaml").read_text(encoding="utf-8")
    )
    validator = Draft7Validator(schema)
    validator.validate(_profile_with_add_new_to(minimal_profile, ADD_NEW_TO))
    validator.validate(minimal_profile)


def test_module_index_with_add_new_to_golden(minimal_profile: dict) -> None:
    """A filled add_new_to renders verbatim in the new column."""
    content = _render(
        _profile_with_add_new_to(minimal_profile, ADD_NEW_TO), MODULE_INDEX_PATH
    )
    assert "| Path | Kind | Boundaries | Куда добавлять новое |" in content
    assert f"| `svc/api` | service | - | {ADD_NEW_TO} |" in content


def test_module_index_without_add_new_to_dash_keeps_column(
    minimal_profile: dict,
) -> None:
    """Absent or empty add_new_to renders a dash — the column header stays
    in the table (stable format, not a conditional table)."""
    for profile in (
        minimal_profile,
        _profile_with_add_new_to(minimal_profile, ""),
    ):
        content = _render(profile, MODULE_INDEX_PATH)
        assert "| Path | Kind | Boundaries | Куда добавлять новое |" in content
        assert (
            "| `svc/api` | service | - | — |"
            in content
        )


def test_module_index_has_no_description_column(minimal_profile):
    body = render_all(minimal_profile, {}, TEMPLATE_VERSION)["ai/module-index.md"]
    assert "| Description |" not in body
    assert "HTTP API service" not in body
    assert "| Path | Kind | Boundaries | Куда добавлять новое |" in body


def test_owners_autonomy_boundaries_section_golden(minimal_profile: dict) -> None:
    """owners.md carries the static autonomy-boundaries frame after the
    table: own zone = autonomous, everything else via the owner; pointers
    back to the tables, no invented client specifics."""
    content = _render(minimal_profile, OWNERS_PATH)
    assert "## Границы автономности агента" in content
    assert "через владельца зоны" in content
    assert "публичный контракт" in content
    assert "ai/module-index.md" in content
    assert "Куда добавлять новое" in content


def test_render_is_deterministic(minimal_profile: dict) -> None:
    """Same profile -> byte-identical module-index and owners."""
    profile = _profile_with_add_new_to(minimal_profile, ADD_NEW_TO)
    for path in (MODULE_INDEX_PATH, OWNERS_PATH):
        assert _render(profile, path) == _render(profile, path)


def test_forbidden_zones_section_dropped_when_empty(minimal_profile: dict) -> None:
    """An empty forbidden_zones list leaves no «Forbidden zones» section at
    all — no `_None declared._` placeholder: silence, not a stub."""
    content = _render(
        {**minimal_profile, "forbidden_zones": []}, MODULE_INDEX_PATH
    )
    assert "Forbidden zones" not in content
    assert "_None declared._" not in content


def test_forbidden_zones_section_kept_when_present(minimal_profile: dict) -> None:
    """With zones the section renders as before (the conditional must not
    eat the golden shape)."""
    content = _render(minimal_profile, MODULE_INDEX_PATH)
    assert "## Forbidden zones" in content
    assert "- `vendor` — do-not-edit" in content
