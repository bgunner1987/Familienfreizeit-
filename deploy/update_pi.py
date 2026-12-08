#!/usr/bin/env python3
"""Update an installed Familienfreizeit backend (installed as 0.4.0, also 0.5.x) to this package version.

Run on the server Pi as the normal user (no sudo), from the *extracted new package*:

    python3 deploy/update_pi.py            # dry run: shows what would change
    python3 deploy/update_pi.py --apply    # backs up, replaces code, rebuilds, restarts

Only program code and documentation are replaced. Data (data/), secrets, deploy/.env,
the Compose file, the installer marker and backups stay untouched. Before replacing,
every changed file is copied to backups/code-<time>/. The rebuild uses the existing
deploy/manage.py update (data backup + rollback image). If the rebuild fails, the
previous code files are restored automatically.
"""

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, UTC
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
DEFAULT_TARGET = Path.home() / "familienfreizeit-bedienpaket-v0.4.0"
LABEL = "bedienpaket-0.4"
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv", "data", "secrets", "backups"}
TOP_FILES = ["README.md", "CHANGELOG.md", "VERSION", "INSTALLATION.md", "TESTBERICHT.md", "PLAN.md", "UPDATE.md"]
DEPLOY_FILES = ["manage.py", "report.py", "update_pi.py"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe(path, base):
    if path.is_symlink() or any(p.is_symlink() for p in path.parents if p == base or base in p.parents):
        raise SystemExit("Unsicherer Pfad (Symlink): " + str(path))


def planned_files():
    files = []
    for path in sorted((SOURCE / "backend").rglob("*")):
        rel = path.relative_to(SOURCE)
        if path.is_file() and not any(p in SKIP_PARTS for p in rel.parts) and path.suffix != ".pyc":
            files.append(rel)
    for name in DEPLOY_FILES:
        if (SOURCE / "deploy" / name).is_file():
            files.append(Path("deploy") / name)
    for path in sorted((SOURCE / "docs").glob("*.md")) if (SOURCE / "docs").is_dir() else []:
        files.append(path.relative_to(SOURCE))
    files += [Path(n) for n in TOP_FILES if (SOURCE / n).is_file()]
    return files


def check_target(target):
    if os.geteuid() == 0:
        raise SystemExit("Bitte als normaler Benutzer ohne sudo starten.")
    if not target.is_dir() or target.is_symlink():
        raise SystemExit("Installiertes Bedienpaket nicht gefunden: " + str(target))
    if target.stat().st_uid != os.getuid():
        raise SystemExit("Installationsordner gehört einem anderen Benutzer.")
    if target.resolve() == SOURCE.resolve():
        raise SystemExit("Bitte das neue Paket in einen eigenen Ordner entpacken, nicht in den Installationsordner.")
    marker = target / "INSTALL_STATE.json"
    safe(marker, target)
    try:
        component = json.loads(marker.read_text()).get("component")
    except (OSError, ValueError):
        raise SystemExit("INSTALL_STATE.json fehlt oder ist unlesbar; kein eigenes Bedienpaket.") from None
    if component != LABEL:
        raise SystemExit("Unerwartetes Bedienpaket (" + str(component) + "); nichts geändert.")
    for name in ["data", "secrets", "deploy/.env"]:
        if not (target / name).exists():
            raise SystemExit("Installation unvollständig (" + name + " fehlt); nichts geändert.")


def changes(target):
    result = []
    for rel in planned_files():
        new, old = SOURCE / rel, target / rel
        safe(old, target)
        if not old.exists() or digest(old) != digest(new):
            result.append((rel, old.exists()))
    return result


def write_atomic(path, body, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".ff-update-")
    with os.fdopen(fd, "wb") as out:
        out.write(body)
        out.flush()
        os.fsync(out.fileno())
    os.chmod(name, mode)
    os.replace(name, path)


def load_manage(target):
    sys.path.insert(0, str(target / "deploy"))
    spec = importlib.util.spec_from_file_location("ff_manage_update", target / "deploy" / "manage.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="wirklich aktualisieren (sonst nur anzeigen)")
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--no-rebuild", action="store_true", help="nur Dateien ersetzen (für Tests)")
    args = parser.parse_args()
    target = args.target.expanduser()
    version = (SOURCE / "VERSION").read_text().strip()
    print(f"Familienfreizeit-Update auf {version}", flush=True)
    check_target(target)
    todo = changes(target)
    if not todo:
        print("Code ist bereits auf diesem Stand. Nichts zu tun.")
        return 0
    for rel, existed in todo:
        print(("  ändern  " if existed else "  neu     ") + str(rel))
    if not args.apply:
        print(f"\n{len(todo)} Dateien würden ersetzt. Zum Ausführen: python3 deploy/update_pi.py --apply")
        return 0
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    backup = target / "backups" / ("code-" + stamp)
    safe(backup.parent, target)
    backup.mkdir(parents=True, mode=0o700)
    restored = []
    for rel, existed in todo:
        if existed:
            (backup / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target / rel, backup / rel)
        restored.append((rel, existed))
    (backup / "UPDATE.json").write_text(
        json.dumps({"to": version, "files": [str(r) for r, _ in todo], "at": stamp}, indent=2) + "\n"
    )
    for rel, _ in todo:
        mode = 0o755 if rel.suffix in {".sh"} or rel.name == "update_pi.py" else 0o644
        write_atomic(target / rel, (SOURCE / rel).read_bytes(), mode)
    print(f"Code ersetzt; vorherige Dateien gesichert in {backup}", flush=True)
    if args.no_rebuild:
        return 0
    try:
        manage = load_manage(target)
        manage.verify(target)
        print("Baue und starte den Backenddienst neu (kann einige Minuten dauern) …", flush=True)
        data_backup = manage.update(target)
    except BaseException as exc:
        for rel, existed in restored:
            if existed:
                shutil.copy2(backup / rel, target / rel)
            else:
                (target / rel).unlink(missing_ok=True)
        print("Update fehlgeschlagen; vorheriger Code wiederhergestellt.", flush=True)
        raise SystemExit(str(exc) or type(exc).__name__) from None
    print(f"Fertig: Backend {version} läuft. Datensicherung: {data_backup}")
    print("Jetzt in Home Assistant die Integration aktualisieren (HA-Paket) und HA neu starten.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
