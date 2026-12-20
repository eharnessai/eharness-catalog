"""Plugin packaging: manifest files and per-runtime install docs exist."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_plugin_manifest_is_valid():
    data = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert data["name"] == "scaffold"
    assert {"version", "description"} <= data.keys()


def test_marketplace_manifest_names_the_plugin():
    data = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    assert data["name"] == "scaffold-dev"
    assert any(p["name"] == "scaffold" for p in data["plugins"])


def test_install_docs_for_every_runtime():
    for rel in (".opencode/INSTALL.md", ".kilo/INSTALL.md", ".dsh/INSTALL.md"):
        assert (ROOT / rel).is_file(), rel
