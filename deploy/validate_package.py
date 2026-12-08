#!/usr/bin/env python3
"""Static install layout/asset checks, not Home Assistant Core validation."""

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
component = ROOT / "custom_components/familienfreizeit"
manifest = json.loads((component / "manifest.json").read_text())
assert manifest["version"] == "0.5.2" and manifest["config_flow"] is True
for path in (
    list((ROOT / "backend").rglob("*.py")) + list(component.rglob("*.py")) + list((ROOT / "deploy").glob("*.py"))
):
    ast.parse(path.read_text(), feature_version=(3, 11))
for path in component.rglob("*.json"):
    json.loads(path.read_text())
for path in [
    "config_flow.py",
    "coordinator.py",
    "websocket.py",
    "frontend/familienfreizeit.js",
    "translations/de.json",
    "translations/en.json",
]:
    assert (component / path).is_file(), path
for path in ["INSTALLATION.md", "README.md", "PLAN.md", "TESTBERICHT.md", "LICENSE", "VERSION"]:
    assert (ROOT / path).is_file(), path
asset = (component / "frontend/familienfreizeit.js").read_text()
assert 'customElements.define("familienfreizeit-card"' in asset
assert not manifest["requirements"]
print("Python-3.11-Syntax, Manifest, Übersetzungen und lokale HA-Assets geprüft. Kein HA-Core-Livetest.")
