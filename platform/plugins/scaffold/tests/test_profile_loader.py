"""Tests for profile_loader error formatting: jq-style paths name the field.

Schema violations surface the offending key in the path, not just the parent
node — the human edits the profile file at the gate and must see which line
to fix ($.testing.notes, not $.testing).
"""

import yaml

import pytest

from generators.profile_loader import ProfileError, load_profile


def _write_profile(tmp_path, profile: dict):
    path = tmp_path / "scaffold.profile.yaml"
    path.write_text(
        yaml.safe_dump(profile, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return path


def test_additional_properties_error_names_the_field(
    tmp_path, minimal_profile: dict
) -> None:
    """An unknown key under a closed object is reported at
    $.testing.notes — the property name from the jsonschema message, not
    the bare parent path."""
    profile = {**minimal_profile, "testing": {"notes": "прогон раз в день"}}
    with pytest.raises(ProfileError) as exc:
        load_profile(str(_write_profile(tmp_path, profile)))
    message = str(exc.value)
    assert "$.testing.notes" in message
    assert "'notes' was unexpected" in message


def test_required_error_names_the_missing_field(
    tmp_path, minimal_profile: dict
) -> None:
    """The required-branch of the same helper: a missing meta.mode reads
    $.meta.mode, not $.meta."""
    profile = {
        **minimal_profile,
        "meta": {k: v for k, v in minimal_profile["meta"].items() if k != "mode"},
    }
    with pytest.raises(ProfileError) as exc:
        load_profile(str(_write_profile(tmp_path, profile)))
    assert "$.meta.mode" in str(exc.value)
