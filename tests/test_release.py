import ast
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release040", ROOT / "deploy/build_release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def python_block(text):
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("python3 -B - <<"))
    return "\n".join(lines[start + 1 : -1]) + "\n"


@pytest.fixture(scope="module")
def packages(tmp_path_factory):
    dest = tmp_path_factory.mktemp("release040")
    release.build(dest)
    return dest


def execute(text, home):
    with (
        patch.object(Path, "home", return_value=home),
        patch.object(os, "geteuid", return_value=1000),
        patch.dict(os.environ, {"FF_EXTRACT_ONLY": "1"}),
    ):
        try:
            exec(compile(python_block(text), "synthetic-transfer-test", "exec"), {"__name__": "__main__"})
        except SystemExit as exc:
            if exc.code not in {None, 0}:
                raise


def test_all_archive_crc_permissions_and_ha_root_layout(packages):
    for archive in packages.glob("*.zip"):
        with zipfile.ZipFile(archive) as z:
            assert z.testzip() is None
            assert all(".." not in Path(i.filename).parts for i in z.infolist())
            assert not any(Path(i.filename).name in {"service_secret", ".env", "auswahl.sqlite"} for i in z.infolist())
    with zipfile.ZipFile(packages / f"familienfreizeit-home-assistant-v{release.VERSION}.zip") as z:
        assert "custom_components/familienfreizeit/frontend/familienfreizeit.js" in z.namelist()
    assert len(list(packages.glob("START_PI_UPDATE_*_Teil_*.txt"))) <= 5


def test_phone_parts_actual_safe_extract_and_idempotent_repeat(packages, tmp_path):
    texts = [p.read_text() for p in sorted(packages.glob("START_PI_UPDATE_*_Teil_*.txt"))]
    for text in texts:
        ast.parse(python_block(text), feature_version=(3, 11))
        execute(text, tmp_path)
    target = tmp_path / ".familienfreizeit-update" / release.TOP
    assert (target / "backend/ff_app/api.py").read_bytes() == (ROOT / "backend/ff_app/api.py").read_bytes()
    assert (target / "deploy/install_pi.py").is_file()
    execute(texts[-1], tmp_path)
    assert not (target / "secrets").exists()  # Extraction test deliberately never starts Docker.
    ast.parse(python_block(next(packages.glob("START_HA_*_iPhone.txt")).read_text()), feature_version=(3, 11))


def test_missing_part_is_not_installed(packages, tmp_path):
    last = sorted(packages.glob("START_PI_UPDATE_*_Teil_*.txt"))[-1]
    with pytest.raises(SystemExit, match="Teil fehlt"):
        execute(last.read_text(), tmp_path)
    assert not (tmp_path / release.TOP).exists()


def test_corrupted_part_is_not_installed(packages, tmp_path):
    texts = [p.read_text() for p in sorted(packages.glob("START_PI_UPDATE_*_Teil_*.txt"))]
    execute(texts[0], tmp_path)
    (tmp_path / ".familienfreizeit-bedienung-update-transfer/1.part").write_bytes(b"SYNTHETIC_CORRUPTION")
    for text in texts[1:-1]:
        execute(text, tmp_path)
    with pytest.raises(SystemExit, match="Teil erneut kopieren"):
        execute(texts[-1], tmp_path)
    assert not (tmp_path / release.TOP).exists()


def test_path_traversal_refused_before_extract(tmp_path):
    malicious = release.archive([("../synthetic-escape.txt", b"SYNTHETIC")])
    with pytest.raises(SystemExit, match="Unsicherer Archivpfad"):
        for text in release.pi_starters(malicious):
            execute(text, tmp_path)
    assert not (tmp_path.parent / "synthetic-escape.txt").exists()


def test_fresh_complete_zip_runs_backend_and_ha_contract_tests(packages, tmp_path):
    with zipfile.ZipFile(packages / f"familienfreizeit-komplett-v{release.VERSION}.zip") as z:
        z.extractall(tmp_path)
    fresh = tmp_path / "familienfreizeit"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_backend.py",
            "tests/test_ha_harness.py",
            "tests/test_ha_setup_contract.py",
            "-q",
        ],
        cwd=fresh,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "33 passed" in result.stdout
