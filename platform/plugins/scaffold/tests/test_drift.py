"""Tests for drift detection (T17): profile.modules[].path vs the actual
tree, surfaced as the update report's Drift block.

Every scenario runs the real update() against a tmp client repo built
through the init orchestration (save_profile -> write_manifest). The
profile on disk must survive every update untouched: drift only suggests
with provenance, a human edits the profile (controller ruling 1).
"""

import yaml

from conftest import ADAPTER_VERSION

from generators.manifest import update, write_manifest
from generators.profile_loader import save_profile
from generators.render import TEMPLATE_VERSION



def _module(path: str) -> dict:
    return {"path": path, "kind": "service", "description": "модуль дрейф-теста"}


def _client_repo(tmp_path, minimal_profile: dict, module_paths: list[str]):
    """Init a tmp client repo whose profile maps exactly module_paths."""
    root = tmp_path / "client"
    root.mkdir()
    profile = {**minimal_profile, "modules": [_module(p) for p in module_paths]}
    save_profile(profile, str(root))
    write_manifest(
        str(root), {"AGENTS.md": "# stub\n"}, profile,
        ADAPTER_VERSION, TEMPLATE_VERSION,
    )
    return root, profile


def _update(root, profile: dict):
    return update(
        str(root), {"AGENTS.md": "# stub\n"}, profile,
        ADAPTER_VERSION, TEMPLATE_VERSION,
    )


def _profile_on_disk(root) -> dict:
    return yaml.safe_load(
        (root / ".scaffold/scaffold.profile.yaml").read_text(encoding="utf-8")
    )


# ── verify-пункты плана: перенос / исчезновение / новый / чистая репа ────────


def test_moved_module_detected_with_provenance(tmp_path, minimal_profile: dict) -> None:
    """Перенос каталога модуля детектится: предложение правки профиля
    с provenance (новый маркер найден, profile указывает старый путь)."""
    root, profile = _client_repo(tmp_path, minimal_profile, ["svc/api"])
    (root / "svc/api").mkdir(parents=True)
    (root / "svc/api/go.mod").write_text("module example.com/api\n", encoding="utf-8")
    (root / "svc/api").rename(root / "svc/api-v2")

    report = _update(root, profile)

    assert report.drift["moved"] == [{
        "from": "svc/api",
        "to": "svc/api-v2",
        "evidence": "svc/api-v2/go.mod",
    }]
    # Переименованный каталог не задваивается «новым модулем».
    assert report.drift["new"] == []
    summary = report.summary()
    assert "svc/api -> svc/api-v2" in summary
    assert "svc/api-v2/go.mod" in summary
    assert "обнови profile.modules[].path" in summary
    # Read-only: генератор профиль не правит — решение за человеком.
    assert _profile_on_disk(root)["modules"][0]["path"] == "svc/api"


def test_vanished_without_candidate(tmp_path, minimal_profile: dict) -> None:
    """Исчезновение без кандидата на перенос — отдельная секция, не «переехал»."""
    root, profile = _client_repo(tmp_path, minimal_profile, ["svc/gamma"])

    report = _update(root, profile)

    assert report.drift["vanished"] == [{"path": "svc/gamma", "evidence": "svc/gamma"}]
    assert report.drift["moved"] == []
    summary = report.summary()
    assert "исчез" in summary
    assert "кандидат на перенос не найден" in summary
    assert _profile_on_disk(root)["modules"][0]["path"] == "svc/gamma"


def test_new_module_outside_map(tmp_path, minimal_profile: dict) -> None:
    """Каталог с модульным маркером вне карты — «новый модуль без описания»;
    вложенные каталоги занятых модулей картой не считаются."""
    root, profile = _client_repo(tmp_path, minimal_profile, ["svc/api"])
    (root / "svc/api").mkdir(parents=True)
    (root / "svc/api/go.mod").write_text("module example.com/api\n", encoding="utf-8")
    (root / "svc/api/nested").mkdir()
    (root / "svc/api/nested/package.json").write_text("{}\n", encoding="utf-8")
    (root / "app/beta").mkdir(parents=True)
    (root / "app/beta/pyproject.toml").write_text("[project]\nname = 'beta'\n", encoding="utf-8")

    report = _update(root, profile)

    assert report.drift["new"] == [{
        "path": "app/beta",
        "evidence": "app/beta/pyproject.toml",
    }]
    summary = report.summary()
    assert "новый модуль без описания" in summary
    assert "app/beta/pyproject.toml" in summary


def test_clean_repo_reports_no_drift(tmp_path, minimal_profile: dict) -> None:
    """Пустой дрейф — одна строка «расхождений нет», не пустой блок."""
    root, profile = _client_repo(tmp_path, minimal_profile, ["svc/api"])
    (root / "svc/api").mkdir(parents=True)
    (root / "svc/api/go.mod").write_text("module example.com/api\n", encoding="utf-8")

    report = _update(root, profile)

    assert report.drift == {"moved": [], "vanished": [], "new": []}
    assert "расхождений нет" in report.summary()
    assert "переехал" not in report.summary()
    assert "исчез" not in report.summary()


# ── механика: похожесть имён, границы, детерминизм ───────────────────────────


def test_move_name_similarity_rules() -> None:
    """Controller ruling 2: prefix/suffix containment или levenshtein <= 2;
    короткие имена сравниваются только на равенство."""
    from analyzers.drift import _levenshtein, _similar

    assert _similar("api", "api-v2")           # prefix
    assert _similar("api", "v2-api")           # suffix
    assert _similar("orders", "orderz")        # levenshtein 1
    assert not _similar("orders", "payments")  # ни того, ни другого
    assert not _similar("go", "go-mod")        # короткое: только равенство
    assert _levenshtein("kitten", "sitting") == 3


def test_drift_is_deterministic(tmp_path, minimal_profile: dict) -> None:
    """Global constraint: тот же дерево — тот же дрейф (сортировка кандидатов
    и новых каталогов, порядок LANGUAGE_MARKERS)."""
    from analyzers.drift import detect_drift

    root, profile = _client_repo(tmp_path, minimal_profile, ["svc/api", "svc/old"])
    for directory, marker in (
        ("svc/api", "go.mod"),
        ("app/newmod", "pyproject.toml"),
        ("app/old2", "package.json"),
    ):
        (root / directory).mkdir(parents=True)
        (root / directory / marker).write_text("x\n", encoding="utf-8")

    first = detect_drift(str(root), profile)
    second = detect_drift(str(root), profile)
    assert first == second
    # svc/old -> app/old2 детектится как перенос по похожему имени.
    assert first["moved"] == [{
        "from": "svc/old",
        "to": "app/old2",
        "evidence": "app/old2/package.json",
    }]
    assert first["new"] == [{"path": "app/newmod", "evidence": "app/newmod/pyproject.toml"}]


# ── move-candidate uniqueness, claimed nesting, walk cap ─────────────────────


def test_nested_marker_inside_claimed_move_target_not_new(
    tmp_path, minimal_profile: dict
) -> None:
    """A marker nested inside an already-claimed move target is not a new
    module: claimed targets count as occupied for the nested check, same as
    mapped module paths."""
    root, profile = _client_repo(tmp_path, minimal_profile, ["svc/api"])
    (root / "svc/api-v2").mkdir(parents=True)
    (root / "svc/api-v2/go.mod").write_text("module example.com/api\n", encoding="utf-8")
    (root / "svc/api-v2/inner").mkdir()
    (root / "svc/api-v2/inner/package.json").write_text("{}\n", encoding="utf-8")

    report = _update(root, profile)

    assert report.drift["moved"] == [{
        "from": "svc/api",
        "to": "svc/api-v2",
        "evidence": "svc/api-v2/go.mod",
    }]
    assert report.drift["new"] == []


def test_one_moved_suggestion_per_vanished_module(
    tmp_path, minimal_profile: dict
) -> None:
    """Several similar directories: exactly one move suggestion per vanished
    module — the first sorted candidate. The rest are not repeated moved
    rows with the same from; the unclaimed look-alike stays honest as a new
    module."""
    root, profile = _client_repo(tmp_path, minimal_profile, ["svc/api"])
    for directory in ("svc/api-v2", "svc/api-v3"):
        (root / directory).mkdir(parents=True)
        (root / directory / "go.mod").write_text(
            "module example.com/x\n", encoding="utf-8"
        )

    report = _update(root, profile)

    assert report.drift["moved"] == [{
        "from": "svc/api",
        "to": "svc/api-v2",
        "evidence": "svc/api-v2/go.mod",
    }]
    assert [item["path"] for item in report.drift["new"]] == ["svc/api-v3"]


def test_walk_cap_adds_truncation_note(
    tmp_path, minimal_profile: dict, monkeypatch
) -> None:
    """Hitting MAX_FILES_WALKED leaves a note in the drift block (and the
    summary): a partial draft is reported as partial, never silent."""
    monkeypatch.setattr("analyzers.drift.MAX_FILES_WALKED", 0)
    root, profile = _client_repo(tmp_path, minimal_profile, ["svc/api"])
    (root / "svc/api").mkdir(parents=True)
    (root / "svc/api/go.mod").write_text("module example.com/api\n", encoding="utf-8")

    report = _update(root, profile)

    assert "возможны пропуски" in report.drift["note"]
    assert "возможны пропуски" in report.summary()
    # Without the cap there is no note key at all (clean draft shape).
    assert set(_clean_drift_shape(report.drift)) >= {"moved", "vanished", "new"}


def _clean_drift_shape(drift: dict) -> set:
    return {key for key in drift if key != "note"}
