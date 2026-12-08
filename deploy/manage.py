#!/usr/bin/env python3
"""Backups and lifecycle for this labelled Compose project only."""

import argparse
from contextlib import contextmanager, closing
from datetime import datetime, UTC
import fcntl
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import sqlite3
import subprocess

import install_pi as installer

ROOT = Path(__file__).resolve().parents[1]


def now_id():
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def verify(root=ROOT):
    if os.geteuid() == 0:
        raise ValueError("Auf dem Server-Pi als user ohne sudo starten")
    if any(
        p.is_symlink()
        for p in [
            root,
            root / "data",
            root / "backups",
            root / "secrets",
            root / "secrets/service_secret",
            root / "deploy/.env",
            root / "INSTALL_STATE.json",
        ]
    ):
        raise ValueError("Unsicherer Projektpfad")
    marker = json.loads((root / "INSTALL_STATE.json").read_text())
    if marker.get("component") != installer.LABEL:
        raise ValueError("Kein eigenes Bedienpaket")
    endpoint = installer.command(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
    if not endpoint.startswith("unix:///") or not os.environ.get("DOCKER_HOST", "unix:///").startswith("unix:///"):
        raise ValueError("Nur lokaler Docker-Endpunkt")
    installer.own_container_ids()


def compose(args, root=ROOT):
    command = [
        "docker",
        "compose",
        "-p",
        installer.PROJECT,
        "--env-file",
        str(root / "deploy/.env"),
        "-f",
        str(root / "deploy/compose.yaml"),
    ]
    subprocess.run(command + args, cwd=root, check=True)


@contextmanager
def stopped_lock(root=ROOT):
    compose(["stop", "backend"], root)
    lockpath = root / "data/service.lock"
    if lockpath.is_symlink():
        raise ValueError("Unsicherer Dienstlock")
    with lockpath.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def backup(root=ROOT):
    directory = root / "backups" / ("snapshot-" + now_id())
    directory.mkdir(parents=True, mode=0o700)
    source = root / "data/auswahl.sqlite"
    if source.is_symlink():
        raise ValueError("Unsichere Datenbank")
    with (
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(directory / "auswahl.sqlite")) as dst,
    ):
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Sicherung nicht konsistent")
    for original, name in [
        (root / "deploy/.env", "environment.txt"),
        (root / "secrets/service_secret", "service_secret"),
    ]:
        shutil.copyfile(original, directory / name)
    files = {}
    for path in directory.iterdir():
        path.chmod(0o600)
        files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    installer.atomic(
        directory / "BACKUP.json",
        json.dumps({"component": installer.LABEL, "version": "0.4.0", "files": files}).encode(),
    )
    return directory


def restore(directory, root=ROOT):
    # A restore candidate is an own backup folder, never an arbitrary archive/path.
    if directory.is_symlink() or directory.resolve().parent != (root / "backups").resolve():
        raise ValueError("Nur eigenes Sicherungsverzeichnis unter backups zulässig")
    manifest = json.loads((directory / "BACKUP.json").read_text())
    if manifest.get("component") != installer.LABEL or set(manifest["files"]) != {
        "auswahl.sqlite",
        "environment.txt",
        "service_secret",
    }:
        raise ValueError("Unbekannte Sicherung")
    for name, digest in manifest["files"].items():
        path = directory / name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Sicherung verändert")
    with closing(sqlite3.connect((directory / "auswahl.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        if (
            db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA user_version").fetchone()[0] != 1
        ):
            raise ValueError("Sicherung nicht lesbar oder Schema unbekannt")
    before = backup(root)
    with stopped_lock(root):
        installer.atomic(root / "data/auswahl.sqlite", (directory / "auswahl.sqlite").read_bytes())
        for suffix in ["-wal", "-shm"]:
            (root / ("data/auswahl.sqlite" + suffix)).unlink(missing_ok=True)
        # Keep the current LAN bind/port. Restore the matching authentication key.
        installer.atomic(root / "secrets/service_secret", (directory / "service_secret").read_bytes())
        (root / "secrets/service_secret").chmod(0o400)
    compose(["up", "-d", "--no-build", "--wait", "--wait-timeout", "120"], root)
    return before


def update(root=ROOT):
    saved = backup(root)
    tag = "familienfreizeit-bedienung:rollback-" + now_id()
    subprocess.run(["docker", "image", "tag", "familienfreizeit-bedienung:0.4.0", tag], check=True)
    installer.atomic(saved / "IMAGE.txt", (tag + "\n").encode())
    try:
        compose(["build", "backend"], root)
        compose(["up", "-d", "--no-build", "--wait", "--wait-timeout", "180"], root)
    except subprocess.SubprocessError:
        print("---- Protokoll des neuen Containers (letzte 60 Zeilen) ----", flush=True)
        try:
            compose(["logs", "--no-color", "--tail", "60", "backend"], root)
        except subprocess.SubprocessError:
            print("(Protokoll nicht abrufbar)", flush=True)
        print("---- Ende Protokoll ----", flush=True)
        subprocess.run(["docker", "image", "tag", tag, "familienfreizeit-bedienung:0.4.0"], check=True)
        compose(["up", "-d", "--no-build", "--wait", "--wait-timeout", "120"], root)
        raise ValueError(
            "Update fehlgeschlagen; vorheriges eigenes Image wieder gestartet. Datensicherung: " + str(saved)
        ) from None
    return saved


def rollback(directory, root=ROOT):
    if directory.is_symlink() or directory.resolve().parent != (root / "backups").resolve():
        raise ValueError("Nur eigenes Rollback-Verzeichnis")
    image_file = directory / "IMAGE.txt"
    if image_file.is_symlink():
        raise ValueError("Unsicherer Image-Nachweis")
    image = image_file.read_text().strip()
    if not re.fullmatch(r"familienfreizeit-bedienung:rollback-[0-9]+Z", image):
        raise ValueError("Kein eigenes Rollback-Image")
    subprocess.run(["docker", "image", "inspect", image], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["docker", "image", "tag", image, "familienfreizeit-bedienung:0.4.0"], check=True)
    return restore(directory, root)


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "action", choices=["status", "backup", "start", "stop", "update", "restore", "rollback", "uninstall"]
    )
    p.add_argument("directory", nargs="?", type=Path)
    a = p.parse_args()
    verify()
    if a.action == "status":
        compose(["ps"])
    elif a.action == "backup":
        print("Konsistente private Sicherung:", backup())
    elif a.action in {"restore", "rollback"}:
        if not a.directory:
            p.error("Sicherungsverzeichnis erforderlich")
        print(
            "Wiederhergestellt; vorheriger Stand:",
            rollback(a.directory) if a.action == "rollback" else restore(a.directory),
        )
    elif a.action == "update":
        print("Eigenes Update abgeschlossen; Rollback-Sicherung:", update())
    elif a.action == "uninstall":
        print("Private Sicherung:", backup())
        compose(["down", "--remove-orphans"])
        print(
            "Nur eigener Backendcontainer entfernt; Daten, Secret, Router und alte Testinstallation bleiben erhalten."
        )
    elif a.action == "start":
        compose(["up", "-d", "--no-build", "--wait", "--wait-timeout", "120"])
    else:
        compose(["stop", "backend"])


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print("Eigener Betrieb angehalten:", str(exc)[:350])
        raise SystemExit(2)
