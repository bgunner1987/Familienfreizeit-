"""Actual standalone launcher and file installer, isolated synthetic HA folders."""

from pathlib import Path
import subprocess
import sys
import zipfile

import pytest

from .test_release import release, python_block


@pytest.mark.parametrize(
    "visible,expected",
    [
        (["homeassistant"], "homeassistant"),
        (["config"], "config"),
        (["homeassistant", "config"], "homeassistant"),
    ],
)
def test_launcher_detects_ha_folder_and_preserves_configuration(tmp_path, visible, expected):
    legacy, current = tmp_path / "config", tmp_path / "homeassistant"
    for name in visible:
        folder = tmp_path / name
        folder.mkdir()
        (folder / "configuration.yaml").write_text("# SYNTHETISCHE EXISTIERENDE HA-KONFIGURATION\n")
    root = Path(__file__).resolve().parents[1]
    files = [
        (str(path), data)
        for path, data in release.source_files()
        if path.parts[0] == "custom_components" or str(path) == "deploy/install_ha.py"
    ]
    payload = release.archive(files, compression=zipfile.ZIP_STORED)
    code = python_block(release.ha_starter(payload, configuration_paths=[str(current), str(legacy)]))
    for _ in range(2):
        result = subprocess.run([sys.executable, "-B", "-"], input=code, text=True, capture_output=True, timeout=30)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "HA-Ordner gefunden: " + str(tmp_path / expected) in result.stdout
        assert "Integration kopiert" in result.stdout
    selected = tmp_path / expected
    assert (selected / "configuration.yaml").read_text() == "# SYNTHETISCHE EXISTIERENDE HA-KONFIGURATION\n"
    assert (selected / "custom_components/familienfreizeit/frontend/familienfreizeit.js").read_bytes() == (
        root / "custom_components/familienfreizeit/frontend/familienfreizeit.js"
    ).read_bytes()
    assert len(list((selected / "familienfreizeit_backups").iterdir())) == 1
    other = current if selected == legacy else legacy
    assert not (other / "custom_components").exists()


def test_launcher_missing_folder_stops_without_installation(tmp_path):
    code = python_block(release.ha_starter(release.archive([]), configuration_paths=[str(tmp_path / "missing")]))
    result = subprocess.run([sys.executable, "-B", "-"], input=code, text=True, capture_output=True, timeout=30)
    assert result.returncode != 0 and "nichts geändert" in result.stderr
    assert not list(tmp_path.iterdir())
