"""Conduct profile wiring tests (conduct Task 1).

The opt-in gate and its cross-field checks: conduct needs task-card
(schema allOf), a conduct section without the target and conduct with a
skipped task-card are loader errors, ask is a closed enum — and a
profile without conduct stays valid.
"""

from __future__ import annotations

import tempfile

import pytest

from generators.profile_loader import (
    ProfileError,
    _schema_violations,
    load_profile,
    save_profile,
)


def with_conduct(minimal_profile: dict, *, task_card: bool = True) -> dict:
    targets = [*minimal_profile["targets"], "conduct"]
    if not task_card:
        targets = [t for t in targets if t != "task-card"]
    return {**minimal_profile, "targets": targets}


def _load(profile: dict) -> dict:
    with tempfile.TemporaryDirectory() as tmp_path:
        path = save_profile(profile, str(tmp_path))
        return load_profile(str(path))


def test_conduct_target_requires_task_card(minimal_profile: dict) -> None:
    """Schema allOf: conduct in targets without task-card in targets is a
    schema violation; with task-card it validates."""
    assert _schema_violations(with_conduct(minimal_profile, task_card=False)) != []
    assert _schema_violations(with_conduct(minimal_profile)) == []


def test_conduct_section_without_target_rejected(minimal_profile: dict) -> None:
    """A conduct section without the conduct target is a contradiction —
    ProfileError naming $.conduct."""
    profile = {**minimal_profile, "conduct": {"ask": ["push"]}}
    with pytest.raises(ProfileError, match=r"\$\.conduct"):
        _load(profile)


def test_conduct_with_task_card_skipped_rejected(minimal_profile: dict) -> None:
    """The loader half of the gate: skipping task-card under an active
    conduct removes the cards the write gate reads — ProfileError."""
    profile = with_conduct(minimal_profile)
    profile["target_skips"] = [
        {"target": "task-card", "reason": "карточек задач в репе нет"}
    ]
    with pytest.raises(ProfileError, match="task-card"):
        _load(profile)


def test_conduct_ask_enum_rejected(minimal_profile: dict) -> None:
    """conduct.ask is a closed enum (commit | push | merge); anything
    else fails the schema."""
    profile = with_conduct(minimal_profile)
    profile["conduct"] = {"ask": ["rebase"]}
    assert _schema_violations(profile) != []


def test_profile_without_conduct_still_valid(minimal_profile: dict) -> None:
    """No conduct anywhere: the minimal profile round-trips unchanged."""
    assert _schema_violations(minimal_profile) == []
    assert _load(minimal_profile)["targets"] == minimal_profile["targets"]
