# Betrieb, Sicherung, Update und Rückbau

Alle folgenden Befehle im neuen Projektverzeichnis als normaler Server-Pi-Benutzer. Einmalige Übernahme bedeutet: danach dort Feedback erfassen, nicht abwechselnd in beiden Datenbanken.

```bash
cd "$HOME/familienfreizeit-bedienpaket-v0.4.0"
python3 deploy/manage.py status
python3 deploy/manage.py backup
python3 deploy/manage.py stop
python3 deploy/manage.py start
```

`backup` verwendet SQLite Online Backup und Integrity Check. Eigene lokale Backups enthalten die Datenbank, das zugehörige Secret und die lokale Umgebung, sind privat und dürfen nicht öffentlich geteilt werden. Kein ZIP-Release enthält diese Dateien. Das Skript meldet den konkreten Sicherungspfad. Zur Wiederherstellung diesen Pfad einsetzen:

```bash
python3 deploy/manage.py restore "$PWD/backups/snapshot-ZEITSTEMPEL"
```

Der Befehl prüft Prüfsummen, Schema und Herkunft, sichert den vorherigen Stand, stoppt nur den eigenen Backendcontainer, sperrt dessen Datenbank, spielt die Sicherung ein und startet diesen Dienst wieder. Die heutige LAN-Adresse/der Port bleiben erhalten; das Secret der Sicherung wird wiederhergestellt. Eine in HA abweichende Secret-Eingabe muss entsprechend korrigiert werden. Backups außerhalb des eigenen backups/-Verzeichnisses werden abgelehnt.

Nach dem geprüften Ersetzen eigener Quellcodedateien kann `python3 deploy/manage.py update` das eigene Image neu bauen. Vorher werden Daten und bisheriges Image gesichert. Bei Startfehler wird das vorige eigene Image erneut gestartet; ein Migrations-/Datenfehler wird dadurch nicht als behoben behauptet. Der gemeldete Sicherungsordner enthält IMAGE.txt. Bewusster vollständiger Rückfall:

```bash
python3 deploy/manage.py rollback "$PWD/backups/snapshot-ZEITSTEMPEL"
```

Ein normaler Datenrestore braucht kein Image. Ein Rollback benötigt zusätzlich das weiterhin lokal vorhandene eigene Rollback-Image; es gibt kein automatisches Image-/Volume-Pruning.

Rückbau: Zuerst in HA die Integration entfernen. Danach auf dem Pi `python3 deploy/manage.py uninstall`. Nur das eigene geprüfte Compose-Projekt wird entfernt; eigene Daten/Backups, ursprünglicher Auswahltest und bestehender Router bleiben erhalten. Wer das Projektverzeichnis danach löschen möchte, sichert zuvor seine privaten Backups. Kein pauschaler Docker-/OS-Prune.

HA-Rückfall: aktuellen Ordner `/config/custom_components/familienfreizeit` sichern und durch den passenden Ordner aus `/config/familienfreizeit_backups/` ersetzen; HA neu starten. Nach einem Update HA-Frontend/Companion-App vollständig neu laden. Assets tragen `?v=0.4.0`; eine nächste Version muss diese Versionskennung ändern.

Fehlersuche: `python3 deploy/report.py` zeigt ohne Secrets die Erreichbarkeit, Vorschlagszahlen und letzte Jobs. Vollständige eigene Containerlogs lokal über `docker compose -p familienfreizeit-bedienung --env-file deploy/.env -f deploy/compose.yaml logs --tail 80 backend` ansehen. Keine fremden Logs oder Datenbanken anfordern. HTTP 401 bedeutet Secret prüfen; 409 laufender Job; 423 alte Woche gesperrt; 422 ungültige/unbelegte Eingabe. Quelle HTTP 200 ohne Events ist kein Importerfolg. NoSegment bleibt ein fehlender Anfahrtspunkt, kein belegter Fähr-Ausfall.

Quelle älter als 72 Stunden: Datumswarnung. Standardmäßig nach sieben Tagen keine aktuelle Freigabe dieser Fakten; konfigurierbar auf 1–21 Tage im erweiterten Profil. Andere Quellen bleiben nutzbar. Ein neuer Routingabruf verlängert den Veranstaltungs-Quellenstand nicht. Archivkarten tragen den damaligen Quellen-/Startpunktstand und sind keine aktuellen Anreisebestätigungen.
