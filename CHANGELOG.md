# Änderungen

## 0.6.0 – 26.12.2026 (nur Home-Assistant-Integration)

Das Pi-Backend bleibt bei 0.5.3 und muss nicht aktualisiert werden. Braucht **Home Assistant 2026.12.0** oder neuer. Entitäten, Verlauf, Karten und Einstellungen bleiben erhalten.

**Behoben:**
- Lehnte das Backend Heimzone oder Wetter ab, blieb die ganze Integration ausgefallen. Jetzt fehlt nur diese Zusatzinfo, die Vorschläge laden trotzdem.
- Nach einem HA-Neustart konnten Heimzone und Prognose bis zu sechs Stunden fehlen, weil Zone oder Wetter-Entität noch nicht geladen waren.
- Die Wetter-Entität ließ sich in den Optionen nicht mehr abwählen. Jetzt vergisst auch das Backend die alte Prognose sofort.
- „Begleitung“ sprang nach dem Umschalten kurz auf den alten Wert zurück.
- Fehler beim Umstellen des Fahrzeugs erscheinen als verständliche Meldung statt nur im Protokoll; unerwartete Antworten des Backends ebenso.

**Neu:**
- **Neu konfigurieren:** Adresse und Secret ändern oder einen neu installierten Pi übernehmen, ohne Entitäten und Verlauf zu verlieren.
- Home Assistant fragt von selbst nach, wenn das Service-Secret nicht mehr stimmt, und meldet ein zu altes Backend unter „Reparaturen“.
- Das Panel ist auch da, wenn der Pi beim HA-Start offline ist, und verschwindet beim Deaktivieren der Integration.
- Namen und Meldungen auf Deutsch und Englisch, eigene Symbole und ein eigenes Logo.

**Geändert:**
- Adresse und Secret stehen nicht mehr in den Optionen, sondern unter „Neu konfigurieren“. Bestehende Einträge werden automatisch umgestellt.
- Die Karte vergleicht das Backend mit der Mindestversion 0.5.0 statt mit ihrer eigenen Version.
- Der Sensor „KI-Status“ ist in neuen Installationen zunächst deaktiviert.
- Das Symbol der Auswahl „Fahrzeug“ wechselt nicht mehr zwischen Verbrenner und Elektroauto.
- Die Integration erfüllt alle zutreffenden Regeln der Qualitätsstufe Platin von Home Assistant (`quality_scale.yaml`, Selbsteinschätzung).

## 0.5.3 – 08.12.2026 (nur Pi-Backend)

- **Start robust gegen gespeicherte Daten:** Ein gespeichertes Profil aus einer anderen Version (unbekannte oder nicht mehr gültige Felder) lässt den Dienst nicht mehr abstürzen; nur die betroffenen Felder fallen auf Standard zurück, alles andere bleibt.
- **Übernahme von Quellen/Zielen kann den Start nicht mehr verhindern;** Fehler werden protokolliert.
- **Update zeigt bei Fehlstart das Container-Protokoll,** bevor es zurückrollt – so ist die Ursache sofort sichtbar.

## 0.5.2 – 08.12.2026

- **Behoben:** Das Docker-Image enthielt `destinations.json` nicht – die recherchierten Ausflugsziele wären auch nach einem erfolgreichen Update nicht erschienen.
- **Karte erkennt ein veraltetes Pi-Backend** (Version kleiner 0.5) und sagt das deutlich, statt Fragezeichen anzuzeigen. Der Samstag/Sonntag-Umschalter erscheint erst, wenn das Backend ihn unterstützt.
- **Behoben:** Mit altem Backend stand bei jedem Termin „Uhrzeit offen“, obwohl die Uhrzeit bekannt war.
- Test prüft jetzt, dass alle Datendateien, die das Backend liest, auch im Docker-Image landen.

## 0.5.1 – 28.11.2026

- **Fahrzeug für die Fahrtkosten:** Verbrenner (l/100 km, €/l) oder Elektroauto (kWh/100 km, €/kWh) im Profil unter „Fahrtkosten“. Karten rechnen mit dem gewählten Fahrzeug; sind beide ausgefüllt, zeigt die Detailansicht beide Werte im Vergleich. Ist für das gewählte Fahrzeug nichts eingetragen, wird das andere genommen.
- **Neue HA-Entität „Fahrzeug“** (Auswahl Verbrenner/Elektroauto) zum schnellen Umschalten, z. B. auf dem Dashboard.
- **Pi-Update per GitHub:** Repository enthält jetzt auch das Backend; `deploy/pi_update.sh` holt den neuesten Stand und spielt ihn über `update_pi.py` ein. Standardwerte im Code sind neutrale Platzhalter (echte Profildaten nur lokal).
- **HACS/GitHub:** Integration liegt im Repository `bgunner1987/Familienfreizeit-` mit `hacs.json`; Manifest verweist auf das Repository. Update-Anleitung jetzt `UPDATE.md`.

## 0.5.0 – 28.11.2026

**Sonntag repariert (drei Ursachen):**
- Auswahl erfolgt jetzt *je Tag*: bis zu 10 Vorschläge für Samstag und eigene 10 für Sonntag. Vorher wurden die Top 10 fürs ganze Wochenende gewählt und am Sonntag danach alles Vergangene gestrichen (nachgestellt: 12 Sonntagstermine → 1 Vorschlag; jetzt 10).
- Lüneburger Kalender wird je Tag abgefragt (bis 6 Seiten à 24 pro Tag statt 3 Seiten fürs Wochenende, chronologisch). Bestätigt der Anbieter den Einzeltagfilter nicht, wird automatisch der bewährte Wochenendfilter mit bis zu 12 Seiten genutzt.
- „Neu prüfen“ am Sonntag liest das laufende Wochenende statt des nächsten.

**Zeigen statt verstecken:** Unklares bleibt sichtbar, mit Hinweis und Punktabzug: geschätzte/unbekannte Fahrzeit, Kleinkind-Eignung unklar, mehrtägige Angebote (Weihnachtsmärkte, Ausstellungen; vorher komplett ausgeschlossen). Ausgeschlossen wird nur Belegtes: gesperrt, Ausschlusswort, ausdrückliche Altersgrenze, berechnete Fahrzeit über dem Limit.

**Fahrzeit:** Ohne exakte Adresse wird der Ort (Ortsliste ~55 Orte, PLZ-Mittelpunkt aus dem lokalen OSM-Adressbestand oder bekannter Ausflugsort) an den lokalen Router gegeben; ohne Router grobe Schätzung (Luftlinie × 1,35, Ø 55 km/h, Elbquerung +15 Min.). Immer als „geschätzt“ gekennzeichnet.

**Lernen:** Sterne, „Interessiert mich/Eher nicht“, Merken, Sperren wirken jetzt auf *ähnliche* Angebote (Kategorie, Ort, Veranstalter-Website, Titelwörter), nicht nur auf genau denselben Termin. Karte zeigt z. B. „Ähnlich wie ‚Kinderflohmarkt Reppenstedt‘ (5★)“. Gewichtung der eigenen Bewertungen 0,10 → 0,30 (nur wenn nie geändert).

**Quellen & Ziele:** 8 recherchierte Ausflugsziele mit Öffnungszeiten je Saison, Schließtagen und Preisen (Biosphaerium, SaLü, Wildpark Lüneburger Heide, Museum Lüneburg, Salzmuseum, alcino, Schiffshebewerk, Wasserturm). 5 weitere Flohmarkt-PLZ-Gebiete. Einmalige Übernahme in bestehende Installationen; Gelöschtes/Bearbeitetes bleibt unangetastet.

**Dashboard:** Umschalter Samstag/Sonntag mit Anzahl, automatisch Sonntag am Sonntag; Hinweis-Chips; „auch Sonntag“; „passt zu euren Bewertungen“; Zeile „Gelernt aus N Rückmeldungen“; kompaktere Karten mit 👍/👎; Kosten zeigen Fahrt auch bei unbekanntem Eintritt.

**Behoben:** Kalenderbericht stürzte ab, wenn nach einem fehlgeschlagenen Kalenderabruf ein erfolgreicher folgte (KeyError).

**Update:** `deploy/update_pi.py` (Sicherung, Neubau über `manage.py update`, automatische Code-Rücknahme bei Fehler) und Copy-Paste-Teile `START_PI_050_UPDATE`. Siehe `UPDATE.md`.

## 0.4.0 + Quellenfix1 – 18.11.2026

Fehlendes, unverändertes Laufzeitmodul `ff_select/social.py` ergänzt. `PublicFetcher.fetch()` importiert es erst beim Aufruf; das ursprüngliche Pi-Paket konnte deshalb gesund starten und alte Karten anzeigen, während jeder frische Quellenabruf vor dem Netzaufruf mit `ModuleNotFoundError` abbrach. Die bisherigen API-/Parser-Tests deckten diese Paketgrenze nicht ab. Neuer isolierter Laufzeit-/Importtest reproduziert den Fehler und prüft den richtigen Netzwerk-Einstieg bis zur Quellen-API. Kleiner Pi-Starter ergänzt die Datei aus der vorhandenen 0.3.4-Installation mit SHA-Abgleich und startet ausschließlich das eigene gesicherte Backend-Update. HA-Dateien, Router, Profile und fremde Dienste benötigen keine Änderung. Frischer Internetlauf im Heimnetz nach Anwendung noch zu bestätigen.

## 0.4.0 – 17.11.2026

Neues getrenntes Bedienpaket auf dem geprüften 0.3.4-Quellen-/Routingkern. Persistente authentifizierte API, HA-Config-/Options-Flow, lokale Assets/Panel/Karten, Quellen- und Profilverwaltung, Besuche/Sterne/Archiv, feste Wochenjobs, Datenübernahme, Backup/Restore/Update/Rollback und Installer. Quellen- und Modellzeit werden getrennt angezeigt. Kein Routergraph-Neuaufbau; keine Jetson-Inbetriebnahme.

Der 0.3.4-Leser für vollständige begrenzte Routerantworten bleibt bytegleich erhalten. Auch der neue HA-HTTP-Client liest vollständige, größenbegrenzte JSON-Antworten über mehrere Chunks. Die noch offene reale Pi-/HA-/iPhone-Abnahme und ursprüngliche Gesamtprodukt-Lücken sind ausdrücklich dokumentiert.
