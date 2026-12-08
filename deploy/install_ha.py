#!/usr/bin/env python3
"""Copy this integration only. An existing directory is backed up before replace."""

import argparse
from datetime import datetime, UTC
from pathlib import Path
import shutil


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    if a.config.is_symlink() or any(p.is_symlink() for p in a.config.absolute().parents):
        raise SystemExit("HA-Konfigurationspfad darf keinen Symlink enthalten")
    cfg = a.config.resolve()
    source = Path(__file__).resolve().parents[1] / "custom_components/familienfreizeit"
    dest = cfg / "custom_components/familienfreizeit"
    if any(p.is_symlink() for p in [cfg / "custom_components", dest, cfg / "familienfreizeit_backups"]):
        raise SystemExit("Symlink im Ziel-/Sicherungspfad; nichts geändert")
    if not cfg.is_dir():
        raise SystemExit("HA-Konfigurationsverzeichnis existiert nicht")
    print("Quelle:", source, "\nZiel:", dest, "\nVorhanden:", dest.exists())
    if not a.apply:
        print("Nur Vorprüfung. Mit --apply kopieren; anschließend HA neu starten.")
        return
    dest.parent.mkdir(exist_ok=True)
    staging = dest.with_name("familienfreizeit.new")
    if staging.exists() or staging.is_symlink():
        raise SystemExit("Stagingpfad existiert bereits; erst prüfen")
    shutil.copytree(source, staging)
    if dest.exists():
        backup = cfg / "familienfreizeit_backups" / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        backup.parent.mkdir(exist_ok=True)
        shutil.move(dest, backup)
    staging.rename(dest)
    print("Integration kopiert. configuration.yaml und Dashboards wurden nicht verändert.")


if __name__ == "__main__":
    main()
