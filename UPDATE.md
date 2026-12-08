# Update auf 0.5.1 (von 0.4.0 oder 0.5.0)

Alle Daten bleiben erhalten: Bewertungen, Besuche, Merkliste, Profil, Quellen, Routencache.
Der Installationsordner auf dem Pi heißt weiterhin `~/familienfreizeit-bedienpaket-v0.4.0`.

## 1. Raspberry Pi (Backend)

**Variante GitHub (empfohlen, Repository muss öffentlich sein):**

```bash
git clone https://github.com/bgunner1987/Familienfreizeit- ~/familienfreizeit-repo   # nur einmal
~/familienfreizeit-repo/deploy/pi_update.sh                                       # jedes Update
```

**Variante A – per iPhone/Copy-Paste:** Die Dateien `START_PI_UPDATE_0.5.1_Teil_1_von_N.txt` … nacheinander
komplett ins Pi-Terminal einfügen (als normaler Benutzer, ohne `sudo`). Erst der letzte Teil startet das Update.

**Variante B – ZIP:** `familienfreizeit-raspberry-pi-v0.5.1.zip` auf den Pi kopieren und in einen *eigenen*
Ordner entpacken (nicht in den Installationsordner), dann:

```
cd familienfreizeit-bedienpaket-v0.5.1
python3 deploy/update_pi.py           # zeigt, was ersetzt wird
python3 deploy/update_pi.py --apply   # sichert, ersetzt, baut neu, startet
```

Was passiert dabei:
1. Prüfung, dass das installierte Bedienpaket (Ordner …v0.4.0) gefunden wird.
2. Alle ersetzten Code-Dateien werden nach `backups/code-<Zeit>/` kopiert.
3. Neuer Code wird eingespielt (nur `backend/`, Doku, `deploy/update_pi.py`; nicht `data/`, `secrets/`, `.env`, Compose).
4. `deploy/manage.py update` sichert die Datenbank, markiert das bisherige Image für Rollback, baut neu und startet.
5. Schlägt der Neubau fehl, laufen automatisch wieder das alte Image **und** der alte Code.

Beim ersten Start legt 0.5.x automatisch an: 8 recherchierte Ausflugsziele (Katalog), 5 zusätzliche
Flohmarkt-PLZ-Gebiete und – nur wenn ihr die Gewichtung nie geändert habt – die neue Gewichtung mit
stärkerem Einfluss eurer Bewertungen. Was ihr später löscht oder selbst bearbeitet, wird nicht wieder überschrieben.

## 2. Home Assistant (Integration + Karte)

**Empfohlen – über HACS (GitHub):** HACS → ⋮ → Benutzerdefinierte Repositories →
`https://github.com/bgunner1987/Familienfreizeit-`, Typ „Integration“ → Familienfreizeit herunterladen.
Künftige Versionen erscheinen dann als Update in HACS. Voraussetzung: Das Repository ist öffentlich.

**Ohne HACS:** `START_HA_0.5.1_iPhone.txt` im HA-Terminal einfügen **oder** den Ordner `custom_components/familienfreizeit`
aus `familienfreizeit-home-assistant-v0.5.1.zip` nach `/config/custom_components/` kopieren.

Danach **HA neu starten** und Browser bzw. Companion-App komplett neu laden (die Karte trägt `?v=0.5.1`).

## 3. Fahrzeug und Einmal neu prüfen

Im Profil unter „Fahrtkosten“ Verbrenner oder Elektroauto wählen und Verbrauch/Preis eintragen (beides möglich). In HA gibt es zusätzlich die Auswahl-Entität „Fahrzeug“.


Im Panel „Neu prüfen“ drücken. Der Lüneburger Kalender wird jetzt getrennt für Samstag **und** Sonntag gelesen.

## Zurück auf 0.4.0

```
cd ~/familienfreizeit-bedienpaket-v0.4.0
python3 deploy/manage.py rollback backups/<Ordner aus der Update-Meldung>
```
Optional die Dateien aus `backups/code-<Zeit>/` zurückkopieren. In HA liegt die alte Integration unter
`/config/familienfreizeit_backups/`.
