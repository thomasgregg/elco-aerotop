"""Keep the public name consistent without changing installation identifiers."""

import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]
COMPONENT = ROOT / "custom_components" / "elco_aerotop"


def test_release_versions_match():
    manifest = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    versions = [pkg["version"] for pkg in lock["package"] if pkg["name"] == project["name"]]
    assert versions == [project["version"]] == [manifest["version"]]


def test_display_names_and_installation_identifiers():
    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    hacs = json.loads((ROOT / "hacs.json").read_text())
    assert manifest["name"] == hacs["name"] == "ELCO Heat Pumps"
    assert manifest["domain"] == COMPONENT.name
    assert hacs["filename"] == "elco_aerotop.zip"
    assert hacs["zip_release"] is True
    for path in [COMPONENT / "strings.json", *(COMPONENT / "translations").glob("*.json")]:
        strings = json.loads(path.read_text(encoding="utf-8"))
        assert strings["title"] == manifest["name"], path
        assert manifest["name"] in strings["options"]["step"]["init"]["title"], path
