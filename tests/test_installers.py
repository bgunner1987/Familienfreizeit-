import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from unittest.mock import patch

import pytest
from ff_app.state import State
from ff_select.store import Store

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy"))
import install_pi
import manage


def source_layout(tmp_path):
    old = tmp_path / "home/familienfreizeit-auswahltest-v0.3.0"
    old.mkdir(parents=True)
    (old / "state").mkdir()
    db = Store(old / "state/auswahl.sqlite")
    db.set_feedback("a" * 24, saved=True)
    db.close()
    export = old / "ergebnisse/fixture/ergebnis.json"
    export.parent.mkdir(parents=True)
    export.write_text(json.dumps({"mode": "SELECTION_FROM_LIVE_EXPORT", "weekend": "2026-11-21", "items": []}))
    root = tmp_path / "new"
    (root / "deploy").mkdir(parents=True)
    return (
        old,
        root,
        {
            "old": str(old),
            "router": str(old.parent / "familienfreizeit-routing"),
            "bind": "192.168.50.20",
            "port": 8766,
            "report": str(export),
            "existing_containers": 0,
        },
    )


def test_actual_file_install_copies_sqlite_generates_private_secret_idempotently(tmp_path):
    old, root, facts = source_layout(tmp_path)
    original = (old / "state/auswahl.sqlite").read_bytes()
    with patch.object(install_pi.subprocess, "run") as run:
        install_pi.install(facts, root)
        token = (root / "secrets/service_secret").read_bytes()
        install_pi.install(facts, root)
    assert (old / "state/auswahl.sqlite").read_bytes() == original
    assert (root / "secrets/service_secret").read_bytes() == token and len(token) > 32
    assert (root / "secrets/service_secret").stat().st_mode & 0o777 == 0o400
    assert (root / "deploy/.env").stat().st_mode & 0o777 == 0o600
    with sqlite3.connect(root / "data/auswahl.sqlite") as db:
        assert db.execute("SELECT saved FROM feedback").fetchone()[0] == 1
    assert all("familienfreizeit-bedienung" in call.args[0] for call in run.call_args_list)


def test_installer_refuses_foreign_marker_and_unknown_data(tmp_path):
    old, root, facts = source_layout(tmp_path)
    (root / "data").mkdir()
    (root / "data/foreign").write_text("unchanged")
    with pytest.raises(ValueError, match="unbekanntes"):
        install_pi.install(facts, root)
    (root / "INSTALL_STATE.json").write_text('{"component":"foreign"}')
    with pytest.raises(ValueError, match="Installationsmarke"):
        install_pi.install(facts, root)
    assert (root / "data/foreign").read_text() == "unchanged"


def test_remote_docker_context_refused_before_any_mutation(tmp_path):
    old, root, facts = source_layout(tmp_path)
    (old / "VERSION").write_text("0.3.4\n")
    router = old.parent / "familienfreizeit-routing"
    router.mkdir()
    (router / "READY.json").write_text(json.dumps({"component": "routing-test-v0.3", "running_verified": True}))
    with patch.object(install_pi, "command", return_value="tcp://untrusted.invalid:2375") as command:
        with pytest.raises(ValueError, match="Unix-Endpunkt"):
            install_pi.preflight(root, old.parent)
    assert command.call_count == 1
    assert not (root / "data").exists()


def test_backup_restore_real_sqlite_integrity_with_mocked_own_container_lifecycle(tmp_path):
    root = tmp_path / "service"
    state = State(root / "data")
    state.store.set_feedback("b" * 24, saved=True)
    (root / "deploy").mkdir()
    (root / "deploy/.env").write_text("FF_PORT=8766\n")
    (root / "secrets").mkdir()
    (root / "secrets/service_secret").write_text("SYNTHETIC_ONLY" * 4)
    saved = manage.backup(root)
    state.store.set_feedback("b" * 24, saved=False)
    state.store.close()
    with patch.object(manage, "compose") as compose:
        before = manage.restore(saved, root)
    assert before.is_dir()
    assert compose.call_args_list[0].args[0] == ["stop", "backend"]
    with sqlite3.connect(root / "data/auswahl.sqlite") as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("SELECT saved FROM feedback").fetchone()[0] == 1
    (saved / "auswahl.sqlite").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="verändert"):
        manage.restore(saved, root)


def test_ha_copy_and_repeat_update_preserves_existing_configuration(tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    (config / "configuration.yaml").write_text("# SYNTHETIC existing config\n")
    command = [sys.executable, str(ROOT / "deploy/install_ha.py"), "--config", str(config), "--apply"]
    for _ in range(2):
        subprocess.run(command, check=True, capture_output=True)
    assert (config / "configuration.yaml").read_text() == "# SYNTHETIC existing config\n"
    assert (config / "custom_components/familienfreizeit/frontend/familienfreizeit.js").is_file()
    assert len(list((config / "familienfreizeit_backups").iterdir())) == 1


def test_ha_symlink_refused_without_mutation(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    linked = tmp_path / "link"
    linked.symlink_to(target, target_is_directory=True)
    result = subprocess.run(
        [sys.executable, str(ROOT / "deploy/install_ha.py"), "--config", str(linked), "--apply"], capture_output=True
    )
    assert result.returncode != 0 and not list(target.iterdir())
