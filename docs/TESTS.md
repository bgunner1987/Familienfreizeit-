# Lokale Prüfungen reproduzieren

Nur eine eigene virtuelle Umgebung; kein sudo, kein globales pip, keine produktiven Geräte. Python mindestens 3.11. Für die DOM-Tests Node mindestens 20.19/22.12; Work verwendete Node 24.22.1. Auf dem produktiven Pi ist Node für den Betrieb nicht nötig.

```bash
cd familienfreizeit-bedienpaket-v0.4.0
python3 -m venv .venv-check
.venv-check/bin/python -m pip install --only-binary=:all: -r backend/requirements.txt -c backend/constraints.txt -r tests/requirements.txt
npm --prefix tests/frontend ci --ignore-scripts --no-audit --no-fund
bash deploy/check.sh
```

Tests benutzen temporäre getrennte Datenbanken und synthetische OSRM-Antworten. Reduzierte reale Faktenfixtures werden ausschließlich zur Parserregression verwendet, nicht produktiv importiert. Der DOM-Test importiert eine ausdrücklich synthetische HTML-Seite, verarbeitet sie mit dem echten Parser/Ranking und lädt die echte mitgelieferte Web Component in jsdom. Ihre Aktionen durchlaufen die reale HA-WebSocket-Funktion und den echten HA-HTTP-Client mit authentifizierten TCP-Anfragen an das lokale Test-Backend. Nur HA-Umgebung und Routerantworten sind ersetzt. Der Browser-/Node-Teil übergibt Test-HA-Nachrichten per Prozesskommunikation; Backend-Secrets verlassen den Python-Testprozess nicht. Ein echter Backendprozess wird beendet/neu gestartet und derselbe SQLite-Stand erneut gelesen.

jsdom ist kein grafischer Browser. docs/DOM_TESTNACHWEIS.json und docs/DOM_BELEGE/ zeigen ausgeführte Bedienpfade bzw. statische DOM-Stände, keine echten HA-/iPhone-Screenshots. Chromium konnte in Work schon vor dem Seitenaufbau wegen `socket() failed: Operation not permitted` nicht starten. HA-Core, echter ARM64-Dockerstart, echte Container-Neustarts und Jetson waren hier nicht verfügbar. Der HA-Harness prüft echte Config-/Options-/Setup-/Bridge-Funktionen mit ersetzten HA-Interfaces, keine gestartete Home-Assistant-Core-Instanz.

Die 0.3.4-Referenztests laufen in ihrem eigenen Importpfad. Ein zusätzlicher Test vergleicht jedes mitgelieferte ff_core/ff_probe/ff_select-Python-Modul des neuen Backends bytegenau mit dieser validierten Referenz. Neue App-/Installationsfunktionen werden separat getestet.

Prüfausgaben: docs/TESTNACHWEISE_040/. Zweiteilige Warnung beim vollständigen pytest-Lauf: Drittanbieter-anyio nutzt einen in pytest 10 entfallenden Alias; aiohttp empfiehlt einen typisierten RequestKey. Beide sind dokumentierte Warnungen, keine verschwiegenen Fehlversuche. Eigene Test-HTTP-Handler sind asynchron. Abgebrochene Entwicklungsversuche wurden korrigiert; nur tatsächliche finale Läufe stehen im Abnahmebericht.

## Integration gegen echtes Home Assistant

`tests_ha/` startet die Integration in einem echten Home-Assistant-Core 2026.12.3; nur das Netz zum Pi ist ersetzt. Dafür ist eine zweite Umgebung mit Python 3.14 nötig, weil Home Assistant andere Paketversionen festlegt als das Backend. Beide Testordner nicht in einem Lauf mischen: `tests/` ersetzt die HA-Module durch einfache Nachbauten.

```bash
python3.14 -m venv .venv-ha
.venv-ha/bin/python -m pip install -r tests_ha/requirements.txt
.venv-ha/bin/python -m pytest tests_ha -p no:respx --cov=custom_components.familienfreizeit --cov-report=term-missing
```
