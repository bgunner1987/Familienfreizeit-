# Quellenbefunde und technische Dokumentation – 17.11.2026

Die folgenden Netzbefunde stammen aus den vom Nutzer ausgeführten echten Pi-Läufen vom 15.–17.11.2026; sie sind keine neu erfundenen Cloud-Livetests. 0.3.4 verwendet vorhandene Quellen-/Detailcaches. Routingstand 14.11.2026 bestätigt nicht erneut den Eventtermin.

| Quelle | Beobachteter Befund |
|---|---|
| Kultur-/Heimatkreis Bleckede, https://www.khk-bleckede.de/veranstaltungen/ | HTML-/RSS-Termine und Einzelheiten auslesbar; kein passender Termin am Zielwochenende im begrenzten Lauf |
| Region Lüneburg, https://www.lueneburg.info/veranstaltungen/veranstaltungskalender/veranstaltungen-in-der-region | Datumsfilter/Pagination und Detailseiten auslesbar; Hauptmenge der 68 gebündelten Wochenendangebote |
| https://www.bleckede-tourismus.de/service/veranstaltungen.html | Landingpage/öffentlicher Kalenderverweis; keine belegten Termine in der Stichprobe |
| https://www.bleckede.de/home/kultur-freizeit-tourismus/veranstaltungen/veranstaltungskalender.aspx | Seite erreichbar, dynamischer Kalender nicht hinreichend ausgelesen |
| https://www.dahlenburg.de/home/kultur-freizeit-tourismus/veranstaltungen/veranstaltungen-events-2.aspx | Ein konkreter Hinweis zum Winterzauber im Zielwochenende erkannt |
| https://kinderflohmarkt.com/de/lueneburg/ | Termine erkannt; keiner am getesteten Wochenende |
| https://www.marktcom.de/ | Kreis-/Detailseiten auslesbar; kein Zielwochenendtermin in begrenzter Abfrage |
| https://meine-flohmarkt-termine.de/de/plz-gebiet/2135 | Termine erkannt; kein Zielwochenendtermin in begrenzter Abfrage |
| https://www.pk.lueneburg.de/detail/veranstaltung/markt-der-moeglichkeiten-und-adventsbasar | Ein Zielwochenendtermin |
| https://archepark-lueneburg.de/ | Ein Zielwochenendtermin; Pkw-Anfahrtspunkt weiterhin ungeklärt |

Exakte Start-URLs stehen in backend/sources.json und market_sources.json. Quellen werden nach Installation zunächst ehrlich als noch nicht im neuen Backend geprüft angezeigt; importierte Eventfakten behalten ihren eigenen alten Quellenstand. Neue Quellen werden öffentlich/DNS-geprüft; Login/Privatnetze/Cloudmetadaten/Redirects ins Privatnetz sind für den Quellenscraper gesperrt. Kein automatischer Social-Media-Login.

Aktuelle offizielle HA-Config-Flow-/Custom-Card-Dokumentation und Docker-Host-Netz-Dokumentation wurden am 17.11.2026 erneut öffentlich geöffnet:

- https://contributors.home-assistant.io/core/integrations/config-flow/
- https://contributors.home-assistant.io/frontend/custom-ui/card/
- https://docs.docker.com/engine/network/drivers/host/

Diese Quellenprüfung ersetzt keinen installierten HA-Core-Test. Weitere ursprünglich vorgegebene Dokumentationen/Ollama/Waze werden nicht als in diesem Bedienpaket neu live abgenommen behauptet. Die unveränderte Router-/Quellenreferenz samt früherer Provenienz liegt unter tests/native034/.
