# Familienfreizeit für Home Assistant

Wochenendplaner für Familien rund um Bleckede und Lüneburg: bis zu zehn passende Vorschläge
für **Samstag und Sonntag**, mit Fahrzeit, Familienkosten (Verbrenner oder Elektroauto),
Merkliste, Besuchen und Sternen. Bewertungen wirken auf ähnliche Angebote – Gutes kommt in
ähnlicher Form wieder, Unpassendes rutscht nach hinten.

Dieses Repository enthält die **Home-Assistant-Integration** samt Dashboard-Karte und Seitenleisten-Panel.
Die Auswahl selbst (Quellen lesen, Fahrzeiten, Ranking) läuft im **Familienfreizeit-Backend auf einem
Raspberry Pi** im Heimnetz. Ohne dieses Backend lässt sich die Integration nicht sinnvoll nutzen.

## Installation über HACS

1. HACS öffnen → Menü **⋮** → **Benutzerdefinierte Repositories**.
2. URL `https://github.com/bgunner1987/Familienfreizeit-` eintragen, Typ **Integration**, hinzufügen.
3. **Familienfreizeit** herunterladen und Home Assistant neu starten.
4. **Einstellungen → Geräte & Dienste → Integration hinzufügen → Familienfreizeit**:
   Backend-URL (lokale IP des Pi, z. B. `http://192.168.x.y:8766`) und Secret aus `deploy/report.py` eintragen.

Neue Versionen erscheinen danach als Update in HACS. Hinweis: HACS funktioniert nur mit **öffentlichen**
Repositories. Das Repository enthält keine Zugangsdaten, Adressen oder Familiendaten.

## Manuelle Installation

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

Siehe [CHANGELOG.md](CHANGELOG.md). Das Pi-Backend wird separat aktualisiert (`deploy/update_pi.py`
bzw. die Copy-Paste-Teile `START_PI_UPDATE_…`); Integration und Backend sollten dieselbe Version haben.

Routingdaten: © OpenStreetMap-Mitwirkende, ODbL. Lizenz: MIT.
