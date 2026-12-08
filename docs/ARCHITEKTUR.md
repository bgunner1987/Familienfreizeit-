# Familienfreizeit – Bedienpaket 0.5.0

**Neu in 0.5.0:** eigene Vorschläge für Samstag *und* Sonntag (Umschalter), Lüneburger Kalender je Tag, mehrtägige Angebote, Unklares sichtbar statt versteckt, Lernen aus Bewertungen auf ähnliche Angebote, 8 recherchierte Ausflugsziele, mehr Flohmarkt-Gebiete. Update-Anleitung: [UPDATE.md](UPDATE.md).

Installierbarer nächster Baustein nach dem erfolgreichen Quellen-/Routingtest 0.3.4 vom 17.11.2026. Eigenes Pi-Backend, echte manuell installierbare HA-Custom-Integration, lokale Custom Card und Quellenverwaltung. Kein GitHub, Git, HACS, Abo oder gekaufter API-Schlüssel erforderlich.

**Dies ist noch keine vollständige Abnahme des ursprünglichen 1.0-Vollauftrags.** Insbesondere Jetson/Ollama, echte HA-Core-/iPhone-Prüfung, flächendeckende Koordinaten und verifizierte Familienpreise sind offen. Der beiliegende TESTBERICHT trennt tatsächliche Tests, Nutzerbefunde und offene Punkte.

## Was funktioniert

- Datenübernahme aus einer konsistenten Kopie der bestehenden 0.3.4-SQLite-Datenbank einschließlich Feedback und Routingcaches. Der letzte echte Quellenbericht wird übernommen; importierte Routen werden für den tatsächlich gewählten Startpunkt neu zugeordnet.
- Authentifizierte LAN-API mit persistenten Favoriten, getrennten Interessen/Ausblenden/Sperren, Besuchen, Notizen und 1–5 Sternen. Bewertungen lassen sich ändern/entfernen. Besuchspausen bleiben unabhängig von guten Sternen wirksam.
- Drei Begleitungsmodi, maximal zehn vielfältige passende Angebote, ehrliche leere Zustände, historische Auswahl und serverseitige Feedbacksperre Montag 20 Uhr. Admins können alte Bewertungen korrigieren. Quellenfehler löschen keine Besuche.
- Vorhandene zehn regionale Quellen einschließlich Flohmarkt-/Basarportalen, öffentliche zusätzliche URLs testen, pausieren, bearbeiten und löschen. HTML/JSON-LD/ICS/RSS/PDF werden vom vorhandenen begrenzten Quellenleser erkannt. Ein Login-Kalender oder eine bloß erreichbare Webseite wird nicht als erfolgreicher Eventimport verkauft.
- Bestehender lokaler OSRM-Router, beide Richtungen, rohe Sekunden für die 60/90-Minuten-Regel, fährfreie Prüfung, höchstens 100 Meter Zuordnung an ein Straßenstück. Kein Graph-Neuaufbau. Keine frei erfundenen Fahrzeiten und kein automatisches Aufweiten bei NoSegment.
- HA Config Flow/Options Flow, Coordinator, Status-/KI-/Veröffentlichungssensor, Neuprüfungsbutton, Begleitungsentität, eigenes Seitenleistenpanel und zwei Kartenansichten. Quellen und Profil erfordern HA-Adminrechte. Browser benutzen ausschließlich die authentifizierte HA-Anbindung.
- Montag 07:00 sammeln, 08:00 veröffentlichen, Freitag 18:00 erneut prüfen; optional Montag 20:10 aus Cache auswählen. Genau ein führender Scheduler, Joblock, persistente Zustände und begrenzte Wiederholung unterbrochener Zeitfenster. Zeitzone Europe/Berlin.
- Nachvollziehbare Familienkosten nur aus expliziten Preisbelegen. Fehlende Kinderfreigrenzen, Park-/Fahrtkosten bleiben unbekannt. Verbrauch, Kraftstoffpreis und Verpflegung sind optionale lokale Annahmen. Keine Budgetgrenze.
- Optionale HA-Tagesprognose beeinflusst nur Angebote mit belegtem Indoor-/Outdoor-Status; fehlende/veraltete Prognosen bleiben neutral. Kein zusätzlicher Wetterdienst. Manuell belegte Dauerziele benötigen konkrete Öffnungsfenster und gegebenenfalls Saisonangaben.

## Architektur und Betrieb

HA-Frontend → HA-WebSocket-Brücke mit Benutzer-/Adminprüfung → lokale Pi-API → eigene SQLite-WAL-Datenbank. Der Pi liest öffentliche Quellen und fragt den bestehenden Router auf `127.0.0.1:5008`. Jetson ist in diesem Baustein nicht verbunden; die regelbasierte Auswahl arbeitet unabhängig davon.

Neuer Projektpfad: `~/familienfreizeit-bedienpaket-v0.4.0`. Eigener Compose-Projektname: `familienfreizeit-bedienung`. API-Port: zuerst 8766, bei Belegung 8767–8775; die konkrete LAN-Adresse und der freie Port werden vor Ort ermittelt. Kein HA-Host wird erfunden.

Der Backendcontainer verwendet auf dem Linux-Pi bewusst das Host-Netz, damit der bereits ausschließlich auf Host-Loopback erreichbare Router erreichbar bleibt. Es gibt deshalb kein separates Docker-Netz und keine Portweiterleitung. Der Backendprozess bindet nur an die geprüfte private LAN-IP; sämtliche API-Endpunkte verlangen das lokale Secret. Kein Docker-Socket und keine fremden Datenvolumes werden eingebunden. Dieser dokumentierte Kompromiss ersetzt in diesem Baustein die ursprünglich gewünschte Netzwerkisolation. Nicht ins Internet weiterleiten; externer Zugriff läuft über HA.

Laufzeitgrenzen: 512 MiB harter RAM-/Swap-Gesamtdeckel, eine CPU, 96 Prozesse; non-root mit lokalem UID/GID, schreibgeschütztes Image, eigenes Datenverzeichnis, Logrotation und Healthcheck. Vorprüfung verlangt mindestens 1536 MiB verfügbaren RAM, 2 GiB freien Datenträgerplatz und aktive Docker-Memory-/Swap-Limits. Imagebau/Download kann zusätzlichen temporären Platz/RAM benötigen und wird nicht als vollständig ressourcenbegrenzt behauptet; es werden ausschließlich Python-Wheels installiert. Kein neuer OSM-Kartenaufbau.

Erster Imagebau benötigt Internet zu Docker Hub und PyPI. Danach sind Quellenabrufe öffentlich, Routing/HA/SQLite lokal. Node/jsdom sind ausschließlich Testwerkzeuge, keine HA-/Pi-Laufzeitabhängigkeit.

## Einstieg

Siehe [INSTALLATION.md](INSTALLATION.md) und [docs/BETRIEB.md](docs/BETRIEB.md). Der vollständige Code enthält reproduzierbare Tests, synthetische DOM-Nachweise und den unveränderten 0.3.4-Referenztest unter `tests/native034/`. Dieser Referenzordner wird nicht installiert oder automatisch gestartet.

Wichtig: Die Datenübernahme ist einmalig. Feedback danach im neuen Bedienpaket erfassen. Die alte Datenbank bleibt als Rückfallstand erhalten und wird nicht in beide Richtungen synchronisiert.

## Grenzen dieses Bausteins

Kein funktionierender Jetson-Endpunkt oder Modell wird angenommen. Kein Waze-Fallback ohne überprüfbare Fähr-/Routeninformationen. Keine Social-Media-Accounts, Cookies, Login-Umgehung oder private Gruppen. Öffentlich belegte Flohmarkt-/Basarportale sind enthalten. Eigenständige Headless-Kalender, OCR-/KI-Extraktion, persistente HTTP-ETag-Caches, zusätzliche frei konfigurierbare Abrufzeitpläne und automatische Aktualisierung der OSM-Karte sind noch nicht Teil dieses Bedienpakets. Quellenintervalle sind hier auf den Wochenlauf festgelegt; Freitag/manuelle Prüfungen sind zusätzliche feste Läufe. Maximale Navigation: Startseite plus begrenzte Detail-/Kalenderseiten, Tiefe 0–1, höchstens 20 Seiten je Quelle und 900 Sekunden Gesamtjob.

Die Koordinatenkorrektur unklarer Event-Eingänge benötigt weiterhin einen belegten Pkw-Anfahrts-/Parkpunkt. Das Paket macht Arche-Park oder Brietlingen nicht allein durch einen größeren Suchradius routbar. Fehlende Preise bleiben sichtbar offen. Vor einem realen Besuch Termin, Reservierung, Öffnung, Kleinkindbegleitung und Wetter beim Original prüfen.

Quellenfakten gehören ihren jeweiligen Anbietern; nur reduzierte Faktenfixtures sind enthalten. Routingdaten: © OpenStreetMap-Mitwirkende, ODbL, https://www.openstreetmap.org/copyright . Keine vollständigen Webseiten, Kartenextrakte oder privaten Haushaltskonfigurationen im Release.
