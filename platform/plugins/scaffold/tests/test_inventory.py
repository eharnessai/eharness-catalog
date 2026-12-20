"""generators.inventory (Task 13): инвентаризация контрактов через файл.

Канал «сабагент -> диск -> рендер» (дизайн 7.2): discover_to_file пишет
записи discover детерминированным JSON и возвращает сводку до 10 строк,
load_inventory читает файл обратно — инвентарь переходит от одного
сабагента к другому через диск, не через ведущего.
"""

import pytest

from generators.inventory import discover_to_file, load_inventory


def test_discover_to_file_roundtrip(tmp_path):
    repo = tmp_path / "repo"
    (repo / "api").mkdir(parents=True)
    (repo / "api" / "openapi.yaml").write_text("openapi: 3.0.0\npaths: {}\n", encoding="utf-8")
    out = tmp_path / "tmp" / "contracts-inventory.json"
    result = discover_to_file(repo, out)
    assert result["path"] == str(out) and len(result["summary_lines"]) <= 10
    assert [e["path"] for e in load_inventory(out)] == ["api/openapi.yaml"]


def test_load_inventory_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_inventory(tmp_path / "nope.json")
