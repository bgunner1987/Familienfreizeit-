#!/usr/bin/env bash
# Familienfreizeit: Pi-Backend aus GitHub aktualisieren (als normaler Benutzer, ohne sudo).
#   Erstes Mal:  git clone https://github.com/bgunner1987/Familienfreizeit- ~/familienfreizeit-repo
#   Danach immer: ~/familienfreizeit-repo/deploy/pi_update.sh
# Holt den neuesten Stand, zeigt die Änderungen und spielt sie über update_pi.py ein
# (Sicherung, Neubau, automatische Rücknahme bei Fehler). Daten bleiben unberührt.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
if [ "$(id -u)" = "0" ]; then echo "Bitte ohne sudo starten."; exit 1; fi
git -C "$REPO" pull --ff-only
echo "Stand: $(cat "$REPO/VERSION") ($(git -C "$REPO" log -1 --format='%h %cs'))"
python3 -B "$REPO/deploy/update_pi.py" --apply "$@"
