# Installation 0.4.0 – vorhandener Server-Pi und separates Home Assistant

Voraussetzung: Der zuletzt bestätigte Auswahltest 0.3.4 liegt weiterhin unter `~/familienfreizeit-auswahltest-v0.3.0`, der fertige Router unter `~/familienfreizeit-routing`. Diese Anleitung verändert weder den Routergraphen noch Paperless, Immich, Frigate, Jetson oder deren Zeitpläne. Kein sudo auf dem Server-Pi, kein globales pip, kein Git/HACS.

## 1. Neues Pi-Paket übertragen

Am iPhone: die nummerierten START_PI_040-Textdateien in Reihenfolge öffnen und jeweils den ganzen Block im bisherigen Server-Pi-SSH-Terminal ausführen. Jeder Teil bestätigt seine eigene SHA256. Erst der letzte vollständige Teil entpackt und startet den eigenen Installer. Fehlende/abgeschnittene Teile führen zum Abbruch; die alten Projektordner werden nicht überschrieben.

Alternativ das Raspberry-Pi-ZIP in das Homeverzeichnis des Servers kopieren. Dort als `user`:

```bash
python3 -m zipfile -e familienfreizeit-raspberry-pi-v0.4.0.zip "$HOME"
cd "$HOME/familienfreizeit-bedienpaket-v0.4.0"
python3 deploy/install_pi.py
python3 deploy/install_pi.py --apply
```

Zuerst `sha256sum -c SHA256SUMS_0.4.0.txt` im Downloadverzeichnis ausführen, soweit die darin genannten Dateien dort vorliegen. Der iPhone-Starter enthält die konkrete ZIP-Prüfsumme bereits.

Die Vorprüfung ermittelt die LAN-Adresse, überprüft Docker-RAM-/Swap-Schutz, freie Ressourcen, den echten letzten Export und den freien API-Port. Bei mehreren LAN-Adressen die tatsächlich lokale gewünschte Adresse setzen: `FF_BIND_IP=DEINE_LOKALE_PI_IP python3 deploy/install_pi.py --apply`. Der Platzhalter ist durch eine vom Vorprüfbericht aufgeführte Adresse zu ersetzen. Es wird keine Adresse geraten.

## 2. Pi-Status und Secret vor Ort lesen

```bash
cd "$HOME/familienfreizeit-bedienpaket-v0.4.0"
python3 deploy/manage.py status
python3 deploy/report.py
cat secrets/service_secret
```

Der Installer druckt die konkrete Backend-URL. `report.py` ist der zur Rückgabe geeignete Kurzbericht. Das Secret nur direkt in Home Assistant einfügen, nicht in einen Chat-Rückbericht. Es wird lokal neu erzeugt und ist in keinem Download enthalten. Scheitert der Imagebau, bleibt die eigene Datenkopie für einen erneuten Start erhalten; Details siehe docs/BETRIEB.md.

## 3. HA-Integration kopieren und HA neu starten

ZIP `familienfreizeit-home-assistant-v0.4.0.zip` enthält `custom_components/familienfreizeit/`. Diesen Ordner in das tatsächliche HA-Konfigurationsverzeichnis kopieren: gewöhnlich `/config/custom_components/familienfreizeit/`. Vorhandenen gleichnamigen Ordner vorher sichern; keine gesamte HA-Konfiguration ersetzen. HA-IP bleibt deine tatsächlich verwendete Adresse.

Optional den START_HA_040-Text im **Terminal von Home Assistant**, nicht im Pi-SSH-Terminal, ausführen. Er benötigt Python 3 und prüft `/config/configuration.yaml`; bei abweichendem Pfad manuell kopieren. Er sichert nur die gleichnamige Integration und kopiert deren Dateien. Oder das HA-ZIP dort entpacken und den enthaltenen Helfer nutzen:

```bash
python3 deploy/install_ha.py --config /config
python3 deploy/install_ha.py --config /config --apply
```

Danach HA über seine Oberfläche neu starten. Es gibt keinen automatischen HA-Neustart. Assets, Panel und Kartenregistrierung erfolgen beim Einrichten der Integration; kein zweites JS-Kopieren, kein CDN und kein manuelles Pflicht-Eintragen einer Lovelace-Ressource.

## 4. In HA einrichten

Einstellungen → Geräte & Dienste → Integration hinzufügen → **Familienfreizeit**. Die vom Pi ausgegebene URL und das lokal erzeugte Secret eingeben. Standardzone `zone.home` prüfen, Begleitung wählen; eine vorhandene `weather.*`-Entity ist optional. Bei unbekannter Zone bleibt die klar bezeichnete öffentliche Bleckede-Näherung aktiv. Die Übernahme der HA-Heimzone löst die Pkw-Prüfung für diesen Startpunkt aus; alte Bleckede-Zeiten werden bis dahin nicht freigegeben.

Die Seitenleiste **Familienfreizeit** öffnet die vollständige Ansicht. Das Familienprofil startet mit neutralen Interessen und anonymen Rollen; Geburtsdaten/Interessen im Reiter Profil prüfen. Für eine kompakte Dashboardkarte ist folgende zusätzliche Karte möglich, ohne bestehende Dashboards zu überschreiben:

```yaml
type: custom:familienfreizeit-card
view: compact
```

`view: full` zeigt die große Karte, `view: sources` die Admin-Quellenansicht. Bei mehr als einer Familienfreizeit-Instanz `entry_id` aus den Attributen des Statussensors ergänzen. Beispiele liegen unter examples/.

## 5. Erstlauf und echte Abnahme

Erst die aus dem echten Export übernommenen Daten und die neuen Heimrouten ansehen. **Aus Cache auswählen** startet keinen kompletten Quellenabruf. **Neu prüfen** prüft die öffentlichen Quellen erneut; laufender Job und Einzelquellenfehler sind sichtbar. Eine Quelle ohne erkannte Fakten bleibt teilweise/nicht unterstützt. Weniger als zehn Vorschläge ist zulässig.

Einen Favoriten setzen, einen tatsächlich vergangenen Besuch speichern, Sterne ändern, HA-/Backendstatus prüfen. Danach nur den neuen Backenddienst mit `python3 deploy/manage.py stop` und `python3 deploy/manage.py start` neu starten und gespeicherte Bewertung erneut öffnen. Diese echte Pi-/HA-/iPhone-Abnahme wurde durch Work nicht ausgeführt. Zur Auswertung genügt `python3 deploy/report.py`; keine Secrets, privaten Koordinaten oder vollständigen Datenbanken senden.
