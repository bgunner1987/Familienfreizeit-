# Familienfreizeit für Home Assistant

Wochenendplaner für Familien rund um Bleckede und Lüneburg: bis zu zehn passende Vorschläge
für **Samstag und Sonntag**, mit Fahrzeit, Familienkosten (Verbrenner oder Elektroauto),
Merkliste, Besuchen und Sternen. Bewertungen wirken auf ähnliche Angebote – Gutes kommt in
ähnlicher Form wieder, Unpassendes rutscht nach hinten.

Das Repository enthält beide Teile:

- `custom_components/familienfreizeit` – **Home-Assistant-Integration** mit Dashboard-Karte und Panel (über den Marketplace installierbar)
- `backend/`, `deploy/` – **Pi-Backend** (Quellen lesen, Fahrzeiten, Ranking, Datenbank) im Docker-Container auf dem Raspberry Pi

Ohne das Backend lässt sich die Integration nicht sinnvoll nutzen. Architektur und Betrieb: [docs/ARCHITEKTUR.md](docs/ARCHITEKTUR.md), [docs/BETRIEB.md](docs/BETRIEB.md).

## Anwendungsfälle

- **Wochenende planen:** Freitags zeigt das Dashboard, was am Samstag und Sonntag in der Nähe passt, mit Fahrzeit und Kosten für die Familie.
- **Mit oder ohne Kind:** Ist das Kind bei den Großeltern, genügt ein Wechsel der Auswahl „Begleitung“, auch per Automation.
- **Wetter mitdenken:** Mit einer Wetter-Entität berücksichtigt das Backend die Prognose bei der Reihenfolge.
- **Erinnern lassen:** Eine Automation meldet sich, sobald neue Vorschläge veröffentlicht sind.

<!-- ha-marketplace:exclude-start -->
## Installation

Voraussetzungen: Home Assistant **2026.12.0** oder neuer und ein laufendes Pi-Backend ab **0.5.0** im
eigenen Netz. Das Backend zuerst installieren: [INSTALLATION.md](INSTALLATION.md).

### Über den Marketplace

Der Marketplace hat HACS in Home Assistant abgelöst. Dieses Repository steht nicht im Katalog und wird
deshalb über seinen Link hinzugefügt. Das kann nur ein Administrator, und der Marketplace verlangt dafür
eine Verbindung mit GitHub.

[![Repository im Marketplace öffnen](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=bgunner1987&repository=Familienfreizeit-&category=integration)

1. Den Knopf oben anklicken – oder im Marketplace **Add from link** wählen und
   `https://github.com/bgunner1987/Familienfreizeit-` als Integration eintragen.
2. **Familienfreizeit** herunterladen und Home Assistant neu starten.
3. Weiter mit [Einrichtung](#einrichtung).

Wer die Integration früher über HACS installiert hat, muss nichts neu einrichten: Eintrag, Entitäten und
Verlauf bleiben. Der Marketplace funktioniert nur mit **öffentlichen** Repositories. Das Repository enthält
keine Zugangsdaten, Heimadressen oder Familiendaten; diese liegen nur lokal auf dem Pi.

### Manuell

Ordner `custom_components/familienfreizeit` nach `/config/custom_components/` kopieren und HA neu starten.
<!-- ha-marketplace:exclude-end -->

## Einrichtung

[![Einrichtung starten](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=familienfreizeit)

**Einstellungen → Geräte & Dienste → Integration hinzufügen → Familienfreizeit.** Die Integration prüft die
Verbindung, bevor sie etwas speichert.

| Feld | Pflicht | Bedeutung |
| --- | --- | --- |
| Backend-URL | ja | Lokale **IP-Adresse** und Port des Pi, z. B. `http://192.168.1.20:8766`. Installer und `deploy/report.py` geben sie aus. Hostnamen und öffentliche Adressen werden abgelehnt, damit das Secret das eigene Netz nicht verlässt. |
| Service-Secret | ja | Entsteht bei der Installation auf dem Pi. `cat secrets/service_secret` im Installationsordner zeigt es an. |
| Heimzone | ja | Startpunkt für die Fahrzeiten, normalerweise `zone.home`. |
| Wetter-Entität | nein | Ihre Tagesprognose bewertet Angebote für drinnen und draußen. |
| Begleitung | ja | Wer normalerweise mitkommt: Mit Kind, Ohne Kind oder Flexibel. |

### Später ändern

- **Heimzone, Wetter-Entität, Begleitung:** Zahnrad am Eintrag. Ein geleertes Wetterfeld schaltet das Wetter ab.
- **Adresse oder Secret:** Menü **⋮** am Eintrag → **Neu konfigurieren**. Ein leeres Secret-Feld behält das bisherige.
  Auch ein neu installierter Pi lässt sich so übernehmen; Entitäten und Verlauf bleiben.
- **Secret falsch geworden:** Home Assistant fragt von selbst nach dem neuen.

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

## Dashboard

Panel „Familienfreizeit“ in der Seitenleiste – oder als Karte:

```yaml
type: custom:familienfreizeit-card
view: compact   # oder: full, sources
```

Eine zusätzliche Lovelace-Ressource ist nicht nötig; die Integration liefert die Karte selbst aus.
Bei mehreren Backends gehört die `entry_id` aus den Attributen des Statussensors in die Karte.

Panel und Karte stehen allen angemeldeten Benutzern offen: ansehen, merken, bewerten, Besuche eintragen.
Profil, Quellen, Katalog und „Neu prüfen“ sind Administratoren vorbehalten.

## Entitäten

Jeder Eintrag legt einen Dienst mit diesen Entitäten an:

| Entität | Art | Bedeutung |
| --- | --- | --- |
| Begleitung | Auswahl | Mit Kind / Ohne Kind / Flexibel |
| Fahrzeug | Auswahl | Verbrenner / Elektroauto – bestimmt die Fahrtkosten auf den Karten |
| Neu prüfen | Taste | Liest alle Quellen neu. Nur für Administratoren und Automationen |
| Status | Sensor | `bereit` oder `läuft`; Attribute `vorschlaege`, `quellenfehler` und `entry_id` |
| Letzte Veröffentlichung | Sensor | Zeitpunkt, zu dem das Backend zuletzt Vorschläge veröffentlicht hat |
| KI-Status | Sensor | Text des Backends zur KI. In neuen Installationen zunächst deaktiviert |

## Aktion `familienfreizeit.refresh`

Startet wie die Taste „Neu prüfen“ einen neuen Lauf. Benutzer brauchen Adminrechte.

| Feld | Pflicht | Bedeutung |
| --- | --- | --- |
| `entry_id` | nein | Eintrag des Backends; nur bei mehreren Backends nötig. Ohne Angabe wird das erste geladene verwendet. |

Läuft schon ein Lauf oder ist der Pi nicht erreichbar, schlägt die Aktion mit einer Meldung fehl.

## Aktualisierung der Daten

- Home Assistant fragt das Backend **alle zwei Minuten** nach Status und Vorschlägen, nach eigenen Aktionen sofort.
- Heimzone und Tagesprognose (14 Tage) gehen beim Start und danach **alle sechs Stunden** an das Backend. Ist die
  Wetter-Entität beim Start noch nicht da, folgt die Prognose, sobald sie verfügbar ist.
- Die Quellen liest das Backend nach eigenem Zeitplan: montags neue Vorschläge, freitags eine Nachprüfung.
- Die Integration spricht nur mit dem eigenen Pi im lokalen Netz, nie mit einem Cloud-Dienst.

## Beispiele

Benachrichtigen, sobald neue Vorschläge da sind. Entitäts-IDs an die eigene Installation anpassen:

```yaml
alias: Neue Vorschläge fürs Wochenende
triggers:
  - trigger: state
    entity_id: sensor.familienfreizeit_letzte_veroffentlichung
    not_from:
      - unknown
      - unavailable
    not_to:
      - unknown
      - unavailable
actions:
  - action: notify.send_message
    target:
      entity_id: notify.mein_handy
    data:
      message: >-
        {{ state_attr('sensor.familienfreizeit_status', 'vorschlaege') }} Vorschläge fürs Wochenende
```

Am Samstagmorgen noch einmal frisch prüfen lassen:

```yaml
alias: Samstags neu prüfen
triggers:
  - trigger: time
    at: "07:30:00"
conditions:
  - condition: time
    weekday: [sat]
actions:
  - action: familienfreizeit.refresh
```

## Fahrtkosten

Im Panel unter **Profil → Fahrtkosten** Fahrzeug wählen und Verbrauch/Preis eintragen
(Verbrenner: l/100 km und €/l; Elektroauto: kWh/100 km und €/kWh). Sind beide Fahrzeuge
ausgefüllt, zeigt die Detailansicht jedes Vorschlags beide Werte im Vergleich.

## Bekannte Einschränkungen

- Quellen, Ausflugsziele und Fahrzeiten sind auf die Gegend um Bleckede und Lüneburg zugeschnitten.
- Die Auswahl „Begleitung“ gilt bis zum nächsten Neustart; danach zählt wieder der Wert aus den Optionen.
- Die Zustände der Entitäten sind immer deutsch, auch wenn Home Assistant auf Englisch läuft; ebenso Karte und Panel.
- Die Backend-URL muss eine IP-Adresse sein. Der Pi braucht deshalb im Router eine feste Adresse.
- Das Backend wird nicht automatisch gefunden.
- Die Auswahl „Fahrzeug“ kann jeder Benutzer mit Zugriff auf die Entität umstellen; sie gilt für alle.

## Fehlerbehebung

| Problem | Ursache und Lösung |
| --- | --- |
| „Pi-Backend nicht erreichbar“, Entitäten nicht verfügbar | Auf dem Pi `python3 deploy/manage.py status` ausführen und die Adresse vergleichen. Home Assistant versucht es von selbst weiter. |
| Home Assistant verlangt ein neues Service-Secret | Das Secret auf dem Pi hat sich geändert: `cat secrets/service_secret` ausführen und eintragen. |
| Reparaturhinweis „Pi-Backend aktualisieren“ | Das Backend ist älter als 0.5.0: `~/familienfreizeit-repo/deploy/pi_update.sh` ausführen. |
| „Eigener Job läuft bereits“ | Es wird schon geprüft. Warten, bis der Sensor Status wieder `bereit` zeigt. |
| Wetter fehlt in der Bewertung | Die Entität muss eine **tägliche** Prognose liefern. In **Entwicklerwerkzeuge → Aktionen** mit `weather.get_forecasts` und `type: daily` prüfen. |
| Alte Karte nach einem Update | Browser oder Companion-App komplett neu laden. |

Für einen Fehlerbericht: Eintrag → Menü **⋮** → **Diagnose herunterladen**. Adresse und Secret sind darin geschwärzt.

<!-- ha-marketplace:exclude-start -->
## Entfernen

1. **Einstellungen → Geräte & Dienste → Familienfreizeit** → Menü **⋮** → **Löschen**. Panel und Entitäten verschwinden sofort.
2. Eigene Dashboard-Karten vom Typ `custom:familienfreizeit-card` löschen.
3. Die Integration im Marketplace entfernen (oder den Ordner `custom_components/familienfreizeit` löschen) und Home Assistant neu starten.
4. Soll auch das Backend weg: im Installationsordner auf dem Pi `python3 deploy/manage.py uninstall` ausführen.
   Eigene Daten und Backups bleiben dabei erhalten, siehe [docs/BETRIEB.md](docs/BETRIEB.md).
<!-- ha-marketplace:exclude-end -->

## Versionen

Siehe [CHANGELOG.md](CHANGELOG.md). Integration (Marketplace) und Pi-Backend (`pi_update.sh`) haben **eigene
Versionsnummern** und müssen nicht gleich sein. Integration 0.6.x arbeitet mit jedem Backend ab 0.5.0; ist das
Backend zu alt, meldet Home Assistant es unter **Einstellungen → Reparaturen**.

Routingdaten: © OpenStreetMap-Mitwirkende, ODbL. Lizenz: MIT.
