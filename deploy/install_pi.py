#!/usr/bin/env python3
"""Own project only. Default preflight is read-only; --apply installs its bounded service."""

import argparse
from contextlib import ExitStack, closing
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import sqlite3
import subprocess
import tempfile
from datetime import datetime, UTC

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "familienfreizeit-bedienung"
LABEL = "bedienpaket-0.4"


def command(args):
    return subprocess.check_output(args, text=True, timeout=20).strip()


def safe(path):
    path = Path(path)
    if path.is_symlink() or any(p.is_symlink() for p in path.parents if p == ROOT or ROOT in p.parents):
        raise ValueError("Symlink in Projekt-/Datenpfad; nichts überschrieben")
    return path


def atomic(path, body):
    path = safe(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".ff040-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(body)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def local_ipv4s():
    data = json.loads(command(["ip", "-j", "address", "show"]))
    result = []
    for interface in data:
        name = interface.get("ifname", "")
        if name.startswith(("lo", "docker", "br-", "veth", "tailscale", "wg")):
            continue
        for row in interface.get("addr_info", []):
            if row.get("family") == "inet" and row.get("scope") == "global":
                value = row["local"]
                ip = ipaddress.ip_address(value)
                if any(ip in ipaddress.ip_network(n) for n in ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]):
                    result.append(value)
    return sorted(set(result))


def own_container_ids():
    ids = command(["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=" + PROJECT]).split()
    for ident in ids:
        data = json.loads(command(["docker", "inspect", ident]))[0]
        if data.get("Config", {}).get("Labels", {}).get("io.familienfreizeit.component") != LABEL:
            raise ValueError("Compose-Projektname wird von einem unbekannten Container verwendet")
    return ids


def preflight(root=ROOT, home=None):
    if os.geteuid() == 0:
        raise ValueError("Als user ohne sudo starten")
    if root.is_symlink() or root.stat().st_uid != os.getuid():
        raise ValueError("Eigener regulärer Projektordner erforderlich")
    home = Path(home or Path.home())
    old = home / "familienfreizeit-auswahltest-v0.3.0"
    router = home / "familienfreizeit-routing"
    for path in [old, router]:
        if path.is_symlink() or not path.is_dir() or path.stat().st_uid != os.getuid():
            raise ValueError("Bestätigte eigene Testkit-/Routingordner fehlen")
    if (old / "VERSION").is_symlink():
        raise ValueError("Unsichere Versionsdatei")
    if (old / "VERSION").read_text().strip() != "0.3.4":
        raise ValueError("Bestätigter Testkit-Stand 0.3.4 erforderlich")
    if (router / "READY.json").is_symlink():
        raise ValueError("Unsicherer Routingnachweis")
    ready = json.loads((router / "READY.json").read_text())
    if ready.get("component") != "routing-test-v0.3" or ready.get("running_verified") is not True:
        raise ValueError("Verifizierter bestehender Router fehlt")
    endpoint = command(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
    if not endpoint.startswith("unix:///"):
        raise ValueError("Nur lokaler Docker-Unix-Endpunkt erlaubt")
    if os.environ.get("DOCKER_HOST") and not os.environ["DOCKER_HOST"].startswith("unix:///"):
        raise ValueError("Entfernter Docker-Endpunkt gesperrt")
    support = command(["docker", "info", "--format", "{{.MemoryLimit}}|{{.SwapLimit}}"])
    if support != "true|true":
        raise ValueError("Harte Docker-RAM-/Swap-Grenzen sind nicht aktiv")
    command(["docker", "compose", "version"])
    containers = own_container_ids()
    memory = {
        line.split(":")[0]: int(line.split()[1])
        for line in Path("/proc/meminfo").read_text().splitlines()
        if len(line.split()) >= 2 and line.split()[1].isdigit()
    }
    if memory.get("MemAvailable", 0) < 1536 * 1024 or shutil.disk_usage(root).free < 2 * 1024**3:
        raise ValueError("Mindestens 1536 MiB verfügbarer RAM und 2 GiB Speicher erforderlich")
    ips = local_ipv4s()
    bind = os.environ.get("FF_BIND_IP") or (ips[0] if len(ips) == 1 else None)
    if not bind or bind not in ips:
        raise ValueError("Mehrdeutige LAN-Adresse. FF_BIND_IP aus den lokalen Adressen setzen: " + ", ".join(ips))
    existing = root / "deploy/.env"
    values = {}
    if existing.is_file():
        if existing.is_symlink():
            raise ValueError("Unsichere .env")
        values = dict(
            line.split("=", 1)
            for line in existing.read_text().splitlines()
            if line and not line.startswith("#") and "=" in line
        )
        if values.get("FF_BIND_IP") not in ips:
            raise ValueError("Gespeicherte LAN-Adresse ist nicht mehr lokal")
        bind = values["FF_BIND_IP"]
    candidates = (
        [int(values["FF_PORT"])]
        if values
        else [int(os.environ["FF_PORT"])]
        if os.environ.get("FF_PORT")
        else range(8766, 8776)
    )
    selected = None
    for port in candidates:
        if not 1024 <= port <= 65535:
            raise ValueError("Ungültiger Port")
        if containers and values:
            selected = port
            break
        with socket.socket() as probe:
            try:
                probe.bind((bind, port))
                selected = port
                break
            except OSError:
                continue
    if selected is None:
        raise ValueError("Kein freier vorgesehener API-Port; nichts geändert")
    exports = [p for p in (old / "ergebnisse").glob("*/ergebnis.json") if p.is_file() and not p.is_symlink()]
    if not exports:
        raise ValueError("Kein vorhandener echter Auswahlbericht")
    report_path = max(exports, key=lambda p: p.stat().st_mtime)
    if report_path.stat().st_size > 2_000_000:
        raise ValueError("Importbericht zu groß")
    report = json.loads(report_path.read_text())
    if report.get("mode") != "SELECTION_FROM_LIVE_EXPORT":
        raise ValueError("Letzter Bericht ist kein echter Quellenexport")
    return {
        "old": str(old),
        "router": str(router),
        "bind": bind,
        "port": selected,
        "report": str(report_path),
        "existing_containers": len(containers),
        "ram_available_mib": memory["MemAvailable"] // 1024,
        "disk_free_mib": shutil.disk_usage(root).free // 1024**2,
    }


def install(facts, root=ROOT):
    if facts["existing_containers"]:
        print(
            "Eigener Dienst existiert bereits; Daten und Secret bleiben erhalten. Start/Update über python3 deploy/manage.py start bzw. update."
        )
        return
    root = Path(root)
    old = Path(facts["old"])
    marker = safe(root / "INSTALL_STATE.json")
    data = safe(root / "data")
    token = safe(root / "secrets/service_secret")
    if marker.exists() and json.loads(marker.read_text()).get("component") != LABEL:
        raise ValueError("Unbekannte Installationsmarke")
    if data.exists() and any(data.iterdir()) and not marker.exists():
        raise ValueError("Nichtleeres unbekanntes Datenverzeichnis; nichts überschrieben")
    with ExitStack() as stack:
        for lockpath in [
            old / "state/selection.lock",
            old.parent / ".familienfreizeit-routing.lock",
            root / ".install.lock",
        ]:
            if lockpath.is_symlink():
                raise ValueError("Unsicherer Projektlock")
            lock = stack.enter_context(lockpath.open("a"))
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Eigener Auswahl-/Routing-/Installationsjob läuft; später erneut starten") from None
        backup = root / "backups" / ("install-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"))
        backup.mkdir(mode=0o700, parents=True)
        if (data / "auswahl.sqlite").is_symlink():
            raise ValueError("Unsichere Datenbank")
        if data.exists() and (data / "auswahl.sqlite").is_file():
            with (
                closing(sqlite3.connect((data / "auswahl.sqlite").as_uri() + "?mode=ro", uri=True)) as src,
                closing(sqlite3.connect(backup / "auswahl.sqlite")) as dst,
            ):
                src.backup(dst)
        data.mkdir(mode=0o700, exist_ok=True)
        if not (data / "auswahl.sqlite").exists():
            source = old / "state/auswahl.sqlite"
            if source.is_symlink():
                raise ValueError("Unsichere Testdatenbank")
            with (
                closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src,
                closing(sqlite3.connect(data / "auswahl.sqlite")) as dst,
            ):
                src.backup(dst)
            (data / "auswahl.sqlite").chmod(0o600)
        atomic(data / "IMPORT_REPORT.json", Path(facts["report"]).read_bytes())
        prefs = old / "local_settings.json"
        if prefs.is_file():
            if prefs.is_symlink() or prefs.stat().st_size > 50000:
                raise ValueError("Unsicheres lokales Profil")
            atomic(data / "IMPORT_SETTINGS.json", prefs.read_bytes())
        if not token.exists():
            atomic(token, (secrets.token_urlsafe(48) + "\n").encode())
        elif token.is_symlink() or len(token.read_text().strip()) < 32:
            raise ValueError("Ungültiges vorhandenes Secret")
        token.chmod(0o400)
        env = f"FF_BIND_IP={facts['bind']}\nFF_PORT={facts['port']}\nFF_UID={os.getuid()}\nFF_GID={os.getgid()}\nFF_ROUTING_DIR={facts['router']}\n"
        if (root / "deploy/.env").exists():
            atomic(backup / "environment.txt", (root / "deploy/.env").read_bytes())
        atomic(root / "deploy/.env", env.encode())
        atomic(
            marker,
            json.dumps({"component": LABEL, "version": "0.4.0", "imported_at": datetime.now(UTC).isoformat()}).encode(),
        )
    args = [
        "docker",
        "compose",
        "-p",
        PROJECT,
        "--env-file",
        str(root / "deploy/.env"),
        "-f",
        str(root / "deploy/compose.yaml"),
    ]
    subprocess.run(args + ["config", "--quiet"], cwd=root, check=True)
    subprocess.run(args + ["up", "-d", "--build", "--wait", "--wait-timeout", "240"], cwd=root, check=True)
    print("Eigener Backenddienst gestartet. Backend-URL:", f"http://{facts['bind']}:{facts['port']}")
    print("Secret liegt nur lokal:", token)
    print("Zum Einfügen in HA lokal lesen: cat", token)
    print(
        "Secret nicht als Rückbericht senden. Erst HA-Integration kopieren, HA neu starten und über Geräte & Dienste hinzufügen."
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    facts = preflight()
    print(json.dumps(facts, ensure_ascii=False, indent=2))
    if args.apply:
        install(facts)
    else:
        print("Nur Vorprüfung. Anwenden: python3 deploy/install_pi.py --apply")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError, sqlite3.Error) as exc:
        print("Installation angehalten:", str(exc)[:350])
        raise SystemExit(2)
