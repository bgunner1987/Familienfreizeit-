# Bedienpaket 0.4.0 – Arbeits- und Abnahmeplan

Stand 17.11.2026. Fortsetzung nach dem vom Nutzer bestätigten Auswahl-/Routinglauf 0.3.4. Kein Git/GitHub/HACS. Keine Heimnetzverbindung von Work; keine produktive Installation durch Work.

Nachtrag 18.11.2026: Der Nutzer hat Backend/HA erfolgreich installiert, echte Karten gezeigt und ein nach App-Neuöffnung erhaltenes Herz bestätigt. Der erste neue Quellenlauf zeigte dagegen Abruffehler. Fehlendes Laufzeitmodul `ff_select/social.py` im Pi-Paket lokal reproduziert; keine Aussage über den gesamten Internetzugriff des Pi daraus abgeleitet.

- [x] Fehler vor jedem DNS-/HTTP-Aufruf im isolierten ursprünglichen Laufzeitpaket reproduzieren.
- [x] Unverändertes fehlendes Modul aus dem bereits geprüften 0.3.4-Kern ergänzen.
- [x] Echten PublicFetcher-Einstieg mit HTTP-Stückelung, robots.txt, Probe, SQLite und Quellen-API ohne Testkit-Importpfad durchlaufen.
- [x] Kleine lesbare Pi-Korrektur mit SHA-Prüfungen, eigener Sicherung/Update und Ablehnung fremder/veränderter Pfade testen.
- [ ] Korrektur und frischen Quellenlauf vom Nutzer im Heimnetz bestätigen lassen.

- [x] Pi-Rückbericht 0.3.4 ausgewertet: Winsen 43/43 Minuten routbar; Arche-Park/Brietlingen ohne Straßensegment innerhalb 100 m bleiben ungeklärt. Sechs vielfältige Pkw-Kandidaten mit Kind.
- [x] Aktuelle HA-Config-Flow-/Custom-Card-Dokumentation öffentlich erneut geprüft.
- [x] Persistentes authentifiziertes Backend mit unveränderter konservativer 0.3.4-Auswahllogik und Kopie der bisherigen Daten bauen.
- [x] HA-Config-/Options-Flow, lokale Assets, Panel, kompakte Karte, Detail-/Feedbackansicht und Adminquellen anbinden.
- [x] Besuche/Bewertungen/Interessen getrennt, Wochenarchiv und Montag-20-Uhr-Sperre serverseitig prüfen.
- [x] Quellenjobs, begrenzte Aktualisierung, vorhandenen lokalen Router und HA-Heimzone verbinden; keine Änderung am Routergraphen.
- [x] Sichere lokale Vorprüfung/Installation mit eigener Sicherung, eigenem Port und generiertem Secret; keine fremden Container oder Pfade ändern.
- [x] Unit-/API-/HA-Harness-/Frontend-/Installertests tatsächlich ausführen, Grenzen differenziert dokumentieren.
- [x] ZIPs erzeugen, CRC/SHA prüfen, herunterladen und dauerhaft bereitstellen.

## Abgrenzung

Das Bedienpaket ist der nächste installierbare Produktbaustein. Die vollständige ursprüngliche Produktabnahme wird nicht vorgetäuscht. Jetson, reale HA-Core-/iPhone-Bedienung, verifizierte Familienpreise und reale HA-Wetterprüfung bleiben soweit nicht ausgeführt ausdrücklich offen. Synthetische Tests werden nie als echte Empfehlungen importiert.

## Vorhandene Infrastruktur schützen

Alte Installation ~/familienfreizeit-auswahltest-v0.3.0, Router ~/familienfreizeit-routing und Port 127.0.0.1:5008 weiterverwenden. Datenübernahme aus konsistenter SQLite-Sicherung in eigenes Verzeichnis; Original bleibt erhalten. Neuer API-Port 8766 nur nach lokaler Bind-Prüfung. Docker-Memory-/Swap-Limits müssen nachweisbar aktiv sein. LAN-Adresse und HA-Adresse nicht erfinden.

Die Abhakungen betreffen gebaute/lokal geprüfte Download-Artefakte; kein 0.4-Modul ist dadurch im Heimnetz installiert. Details und Grenzen in TESTBERICHT.md.
