# Familienfreizeit für Home Assistant

Wochenendplaner für Familien rund um Bleckede und Lüneburg: bis zu zehn passende Vorschläge
für **Samstag und Sonntag**, mit Fahrzeit, Familienkosten (Verbrenner oder Elektroauto),
Merkliste, Besuchen und Sternen. Bewertungen wirken auf ähnliche Angebote – Gutes kommt in
ähnlicher Form wieder, Unpassendes rutscht nach hinten.

Das Repository enthält beide Teile:

- `custom_components/familienfreizeit` – **Home-Assistant-Integration** mit Dashboard-Karte und Panel (über HACS installierbar)
- `backend/`, `deploy/` – **Pi-Backend** (Quellen lesen, Fahrzeiten, Ranking, Datenbank) im Docker-Container auf dem Raspberry Pi

Ohne das Backend lässt sich die Integration nicht sinnvoll nutzen. Architektur und Betrieb: [docs/ARCHITEKTUR.md](docs/ARCHITEKTUR.md), [docs/BETRIEB.md](docs/BETRIEB.md).

## Installation über HACS

1. HACS öffnen → Menü **⋮** → **Benutzerdefinierte Repositories**.
2. URL `https://github.com/bgunner1987/Familienfreizeit-` eintragen, Typ **Integration**, hinzufügen.
3. **Familienfreizeit** herunterladen und Home Assistant neu starten.
4. **Einstellungen → Geräte & Dienste → Integration hinzufügen → Familienfreizeit**:
   Backend-URL (lokale IP des Pi, z. B. `http://192.168.x.y:8766`) und Secret aus `deploy/report.py` eintragen.

Neue Versionen erscheinen danach als Update in HACS. Hinweis: HACS funktioniert nur mit **öffentlichen**
Repositories. Das Repository enthält keine Zugangsdaten, Heimadressen oder Familiendaten; diese liegen nur lokal auf dem Pi.

## Pi-Backend aktualisieren

Einmalig auf dem Pi (als normaler Benutzer, ohne `sudo`):

```bash
git clone https://github.com/bgunner1987/Familienfreizeit- ~/familienfreizeit-repo
python3 ~/familienfreizeit-repo/deploy/update_pi.py --apply
```

Danach bei jeder neuen Version nur noch:

```bash
~/familienfreizeit-repo/deploy/pi_update.sh
```

Das Skript holt den neuesten Stand, sichert Code und Datenbank, ersetzt nur Programmcode im bestehenden
Installationsordner `~/familienfreizeit-bedienpaket-v0.4.0`, baut den Container neu und nimmt bei einem
Fehler alles automatisch zurück. Daten, Secret, `.env` und Compose-Datei bleiben unberührt.
Erstinstallation und Betrieb: [INSTALLATION.md](INSTALLATION.md), [UPDATE.md](UPDATE.md).

## Manuelle Installation der Integration

Ordner `custom_components/familienfreizeit` nach `/config/custom_components/` kopieren und HA neu starten.

## Dashboard

Panel „Familienfreizeit“ in der Seitenleiste – oder als Karte:

```yaml
type: custom:familienfreizeit-card
view: compact   # oder: full, sources
```

Eine zusätzliche Lovelace-Ressource ist nicht nötig; die Integration liefert die Karte selbst aus.

## Entitäten

- **Begleitung** (Auswahl): Mit Kind / Ohne Kind / Flexibel
- **Fahrzeug** (Auswahl): Verbrenner / Elektroauto – bestimmt die Fahrtkosten auf den Karten
- Status-, KI- und Veröffentlichungssensor, Button „Neu prüfen“

## Fahrtkosten

Im Panel unter **Profil → Fahrtkosten** Fahrzeug wählen und Verbrauch/Preis eintragen
(Verbrenner: l/100 km und €/l; Elektroauto: kWh/100 km und €/kWh). Sind beide Fahrzeuge
ausgefüllt, zeigt die Detailansicht jedes Vorschlags beide Werte im Vergleich.

## Versionen

Siehe [CHANGELOG.md](CHANGELOG.md). Integration (HACS) und Pi-Backend (`pi_update.sh`) sollten dieselbe
Version haben – nach einem HACS-Update also auch den Pi aktualisieren.

Routingdaten: © OpenStreetMap-Mitwirkende, ODbL. Lizenz: MIT.
