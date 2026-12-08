# Testbericht 0.5.1 (28.11.2026)

0.5.1 ergänzt die Fahrzeugwahl: zusätzlicher Test `test_vehicle_choice_combustion_or_electric`; Profilformular im Browser gerendert. Insgesamt 16 neue Tests + 5 Release-Tests bestanden.

## Stand 0.5.0

Ausgeführt in einer Linux-Testumgebung ohne Netz, ohne Docker und ohne `aiohttp`:

| Prüfung | Ergebnis |
|---|---|
| `tests/test_v050.py` (15 Tests: Sonntag, Tagesfilter, mehrtägige Angebote, weiche Filter, Altersgrenze, Lernen, Kalender je Tag inkl. Rückfall, Seeds/Migration, Saison-Öffnung, Ortsliste, Kosten) | 15/15 bestanden |
| Nachstellung 0.4.0-Fehler: 40 Samstags- + 12 Sonntagstermine, Ansicht am Sonntag | 0.4.0: 1 Vorschlag · 0.5.0: 10 |
| Engine `route_and_publish` ohne Router mit Katalog + Schätzung | läuft, Ziele mit „geschätzt“ |
| HA-Karte in Headless-Chrome mit echten Backend-Daten (Sa/So-Umschalter, Chips, Lernzeile) | gerendert, keine JS-Fehler |
| `deploy/update_pi.py` gegen Kopie einer 0.4.0-Installation: Trockenlauf, Anwenden, Wiederholung, simulierter Build-Fehler | Daten/.env unberührt, Sicherung angelegt, idempotent, Code bei Fehler zurück |
| Release-Bau, ZIP-CRC, Copy-Paste-Teile entpacken | siehe ARCHIVPRUEFUNG_050.json |

**Nicht ausgeführt (bitte beim Update beobachten):** API-Tests mit `aiohttp` (`test_backend.py`, `test_engine.py`; an 0.5.0 angepasst, aber hier nicht lauffähig), Docker-Neubau auf dem Pi, echter Abruf der Quellen (Lüneburg-Einzeltagfilter ist gegen das bekannte Seitenformat getestet; ob der Anbieter `date,X,X` bestätigt, zeigt erst der echte Lauf – sonst greift automatisch der Wochenendfilter), echte HA-Instanz.

---

# Testbericht Bedienpaket 0.4.0 – 17.11.2026

**Nachtrag 18.11.2026 – Quellenfix1:** Der Nutzer hat die reale HA-Installation, Kartenansicht und Favoritenpersistenz beim App-Neuöffnen bestätigt. Das ist kein Backend-Neustarttest. Sein anschließender neuer Quellenlauf zeigte mehrere Abruffehler mit null neuen Datensätzen. Lokal exakt reproduziert: `ModuleNotFoundError: No module named 'ff_select.social'` bei `PublicFetcher.fetch()`, noch vor DNS/HTTP. Die fehlende Datei war im Original-Testkit vorhanden, wurde aber nicht in den Laufzeit-Unterordner des neuen Backendpakets übernommen. Die bisherigen Tests waren an dieser Paketgrenze unzureichend; die alte grüne Testzahl belegt diesen frischen Abruf nicht.

Korrektur: unveränderte Datei mit SHA256 `586dbadfa3a485f8857b7ddc17924b78c72513231cef0c33cbd30e67a4995468` ergänzt. Neue isolierte Tests starten nur mit dem tatsächlich gelieferten Laufzeitpfad, ohne das vollständige Referenz-Testkit auf dem Importpfad. Der Test ohne Datei reproduziert den Fehler. Mit Datei bleiben Social-Media-Grenzen aktiv; ein echter lokaler HTTP-Server liefert robots.txt und eine synthetische, in kleinen TCP-Stücken übertragene Veranstaltungsseite. Der echte Fetcher/Parser/Collector speichert einen Datensatz in SQLite, die echte Quellen-API meldet `supported`, und nach Schließen/Neuöffnen der Datenbank bleibt der Datensatz erhalten. Nur die DNS-/SSRF-Grenze wird für genau diese lokale synthetische Testadresse ersetzt; das ist ausdrücklich kein öffentlicher Internetabruf.

Der kleine Starter `deploy/START_PI_040_QUELLENFIX1.txt` wurde mit echten temporären Dateibäumen ausgeführt: SHA-geprüfte Ergänzung, Wiederholung, keine Änderung der Quelldatei/des Routers, Ablehnung abweichender Quelldatei/Laufzeitdatei, Symlinks und falscher Maschine. Docker-Lebenszyklus dabei ersetzt; echter Docker-Neubau/Container-Import und neuer öffentlicher Quellenlauf auf dem Pi bleiben nach Anwendung zu bestätigen. Die Korrektur verändert keine Auswahl-/Fährregeln und keine HA-Datei. Detaillierter Nachweis: `docs/QUELLENFIX1_20261118.md`.

Gesamtcheck für Quellenfix1 tatsächlich erneut ausgeführt: **74 App-/API-/HA-/Installer-/Releaseprüfungen**, **181 native Prüfungen + 19 Subtests**, **7 native JS-Prüfungen**, **8 DOM-Bediennachweise** bestanden; Ruff/mypy/Syntax ebenfalls erfolgreich. Ausgaben in `docs/TESTNACHWEISE_QUELLENFIX1/`. Die historische Tabelle und der Modulstatus unten geben den Auslieferungsstand vom 17.11. wieder; die reale HA-Installation und Karten-/Favoritenbedienung sind inzwischen durch den Nutzer belegt. Neuabruf nach Quellenfix1 und echtes Backendneustart-Verhalten im Heimnetz bleiben offen.

Dieses Paket ist ein weiterer installierbarer Produktbaustein. Kein Heimnetz-/SSH-Zugriff aus Work; kein behaupteter vollständiger 1.0-Abnahmestatus. Der Nutzerbefund 0.3.4 und die neuen lokalen Tests werden getrennt aufgeführt.

## Tatsächlicher Pi-Befund, vom Nutzer übermittelt

0.3.4: 136 Instanzen → 68 Wochenendangebote für 21./22.11.2026. 22 direkte Quellkoordinaten + eine belegte Übernahme am exakt gleichen Ort. Lokaler Router erreichbar. Sechs Pkw-geprüfte Kandidaten mit Kind, jeweils zehn ohne Kind/flexibel. Winsen nun 43/43 Minuten. Arche-Park und Brietlingen: kein Pkw-Straßenstück innerhalb 100 m; unbekannt, keine erfundenen Zeiten. Hobbymarkt Südheide 69/69 und Fallingbostel 82/82 scheitern korrekt an 60 Minuten ohne Sonderausnahme. OSM-Stand 14.11.2026, Bleckede-Näherung, keine Live-Verkehrszeit. Diese Daten sind keine erneute Veranstaltungsbestätigung.

## Neue lokal ausgeführte Prüfungen

| Prüfung | Ergebnis / tatsächliche Grenze |
|---|---|
| App-/API-/HA-Harness-/Installer-Prüfungen | 60 bestanden; echte API-Funktionen, echter lokaler HTTP-Client, Temp-SQLite und Dateikopien; Docker-Startbefehle/HA-Interfaces teils ersetzt |
| Native 0.3.4-Regression | 181 bestanden, 19 Subtests; Parser, HTTP-/SSRF-/Redirect-/Fehlerfälle, Datums-/DST-/Serien-/Routing-/Fährregeln, lokale Kartenwerkzeuge mit kleinen OSM-Fixtures |
| Native JS-Interaktionsprüfungen | Sieben bestanden; keine HA-Core-Instanz |
| Neues DOM-E2E | Acht Bediennachweise bestanden: synthetische HTML-Seite → echter Parser → SQLite → Ranking → echte Karte → HA-Bridge/HTTP-Client → API → Besuch/4 Sterne → tatsächlicher Backendprozess-Neustart → Daten erhalten |
| HA Setup/Config/Options/Assets | Reale Integrationsfunktionen im HA-Harness ausgeführt; statisches Manifest, Übersetzungen, Ressourcen und lokale Assets zusätzlich geprüft; kein gestarteter HA Core |
| Backup/Restore | Echte SQLite-Sicherung/Integritätsprüfung/Rückspielung und Tamper-Abweisung; dazu ausschließlich eigene Containerbefehle gemockt |
| Scheduler | Montag 07:00/08:00/20:10, Freitag 18:00 seriell/idempotent und unterbrochener Neustartfall mit Berliner Testuhr geprüft; reale Woche nicht abgewartet |
| Rollen/Archiv | Fehlende Authentifizierung/Benutzer-Admin-Trennung, Montag-20-Uhr-Sperre, administratives Korrigieren und Umgehungsversuch mit neuer Wochenangabe geprüft |
| Herkunft/Fail-soft | Quellenfehler behalten alte Evidenz und blockieren andere Quelle nicht; Demo-Verzeichnis für Produktion gesperrt; kein neuer Live-Quellenabruf als Offline-Test ausgegeben |
| Preise/Wetter | Zwei Erwachsene/Kind, keine angenommene Kinderfreigrenze, Ohne-Kind-Kosten, Schaltjahrgeburtstag; Wetter nur bei belegtem Indoor-/Outdoor-Status, veraltete Prognose neutral |
| Ruff / mypy / Syntax | Ergebnisse der finalen Läufe in docs/TESTNACHWEISE_040/; Python-3.11-Syntax, JS-Syntax und lokale Paketstruktur |
| ARM64-Abhängigkeiten | 19 erforderliche ARM64/Python-3.11-Wheels tatsächlich aufgelöst und heruntergeladen; kein ARM64-Containerlauf |
| ZIP / iPhone-Starter | Drei ZIPs mit CRC/SHA; sechs Releaseprüfungen bestanden, inklusive echter Teilzusammensetzung, Wiederholung, fehlendem/beschädigtem Teil, Pfadsperre und 33 bestandenen Backend-/HA-Prüfungen aus frisch entpacktem Gesamtarchiv; ARCHIVPRUEFUNG_040.json enthält die finalen Dateiprüfsummen |

Laufzeit der Work-Prüfungen: Python 3.12.14, Node 24.22.1, aiohttp 3.14.4, Pydantic 2.13.4, lxml 6.1.1, python-dateutil 3.0.0, pypdf 6.21.4, tzdata 2026.6. Geplantes Container-Python 3.11. Getestete Hauptabhängigkeiten in backend/constraints.txt. Es wurden nur eigene Testumgebungen verwendet, keine Hostpakete global installiert.

## Modulstatus

| Modul | Gebaut | Lokal getestet | Im Heimnetz installiert | Noch nicht live verifiziert |
|---|---|---|---|---|
| Quellen-/Parserkern 0.3.4 | ja | ja | laut Nutzer bereits vorhanden | neue Quellenläufe im 0.4-Dienst offen |
| Fährfreier OSRM-Router | vorhandenen weiterverwendet | Regeln/Mocks/kleine OSM-Fixtures | laut Nutzer bereits vorhanden | neue konkrete Heimrouten offen |
| Backend/API/SQLite 0.4.0 | ja | ja | nein | Docker-ARM64 und laufende Pi-API |
| HA-Integration 0.4.0 | ja | Harness | nein | tatsächlicher HA Core/Host/Port/Assetladung |
| Kompakt-/Voll-/Detail-/Quellen-UI | ja | DOM-E2E | nein | grafischer Browser/iPhone/Licht-Dunkel-Sichtprüfung |
| Wochenjobs/Archiv/Lernen | ja, regelbasiert | simulierte Uhr/Neustart | nein | produktive Wochenläufe |
| Kosten/Wetter/Dauerziele | ja, belegabhängig | synthetisch geprüft | nein | Quellenpreise, reale Öffnungen und HA-weather |
| Installer/Backup/Restore/Rollback | ja | Dateien/SQLite real, Dockeraufrufe ersetzt | nein | echter eigener Container-Lebenszyklus |
| Jetson/Ollama | in diesem Paket nicht angebunden | deterministischer Betrieb ohne Jetson geprüft | nein | Endpoint/Modell/RAM-/STT-Koordination offen |

## Offene Fehler und Grenzen

Keine bekannte fehlgeschlagene finale Python-Prüfung. Zwei dokumentierte Testwarnungen: anyio verwendet einen in pytest 10 entfallenden Alias; aiohttp empfiehlt einen typisierten RequestKey. Entwicklungsfehler bei der Sicherung von SQLite-WAL-Begleitdateien wurden vor der Lieferung behoben und der Restore erneut erfolgreich geprüft.

Chromium konnte in Work vor jedem Seitenaufbau nicht starten: `socket() failed: Operation not permitted`, anschließend ptrace-Verbot. Deshalb keine erfundenen Screenshots. docs/DOM_TESTNACHWEIS.json und docs/DOM_BELEGE/ sind die tatsächlichen Kompakt-/Voll-/Detail-/Quellen-Nachweise, ausdrücklich synthetisch und ohne visuelle Abnahme.

Docker-CLI/Daemon und HA Core stehen in Work nicht zur Verfügung. Container-Neustart und manuelles HA-Update wurden daher nicht als echte Gerätetests ausgegeben. Es gibt einen echten Python-Backendprozess-Neustart plus Installer-/HA-Harness-Tests. Der Installer führt die lokale Docker-Vorprüfung und Healthchecks erst auf dem Pi aus.

Fachlich offen: Kleinkindkomfort/Begleitung, fehlende Anfahrtspunkte/Koordinaten, Familienpreise/Reservierungen, vollständige regionale Abdeckung und dynamische Kalender ohne auslesbare öffentliche Daten. Technisch offen für die vollständige 1.0-Abnahme: Jetson, zusätzliche Headless-/KI-Extraktion, persistente HTTP-ETag-Caches, weitere frei konfigurierbare Zeitpläne, umfassende Event-Versionierung. Zeitfenster werden höchstens zwei Stunden nachgeholt; spätere Ausfälle erfordern eine manuelle Prüfung. Details in README.md, keine vollständige ursprüngliche Produktabnahme behauptet.
