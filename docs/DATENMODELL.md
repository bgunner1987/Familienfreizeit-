# Datenmodell und API

Native SQLite-Schema-Version 1 bleibt erhalten: details, routes, markets, runs, hints, visits, ratings, feedback, schema_version. Backend-Erweiterung `PRAGMA user_version=1`: app_meta, app_preferences, app_snapshots, app_items, app_drafts, app_sources, app_source_events, app_jobs, app_job_keys, app_schedule, app_visit_context, app_visit_notes, app_feedback, app_catalog, app_audit. Fremdschlüssel aktiv, WAL, 15 Sekunden Busy Timeout. Eine unbekannte neuere Version wird abgewiesen. Das neue Verzeichnis beginnt aus einer konsistenten Kopie; kein In-Place-Umbau der Originaldatenbank.

Besuchs-ID bleibt die stabile native Kennung aus Angebots-ID und Besuchsdatum. Sterne referenzieren einen Besuch und sind getrennt von Herz, Interesse, Ausblenden und Sperre. Der ursprüngliche Wochenkontext eines Besuchs verhindert, dass ein regulärer Nutzer eine alte Bewertung durch Angabe einer neuen Woche wieder öffnet. Historische Angebotsdatensätze bleiben auch nach Wegfall aus neuen Wochen erhalten.

API-Basis `/api/v1`, Bearer-Authentifizierung auf allen Endpunkten. HA-Admins verwenden das lokale Service-Secret, reguläres Feedback einen daraus abgeleiteten gesonderten HMAC-Schlüssel. Browser erhalten beide nicht. Öffentlich lesbare URL bedeutet bei Quellen nicht frei zugängliche Pi-API.

GET health/status/current-week/previous-week/recommendations?mode=with_child|adults|flexible&week=YYYY-MM-DD/archive/history/item-details/ID/job/status. Admin: sources/ID, preferences, catalog, diagnostics. Schreibwege: PUT items/ID/bookmark|feedback|rating, POST items/ID/visit, DELETE Besuch nur Admin; Quellen CRUD+POST sources/ID/test, PUT preferences/context, POST refresh, Dauerziele POST catalog/PUT catalog/ID. Archiv/History unterstützen Offset; Archive zusätzlich Limit. Refresh unterstützt X-Idempotency-Key. Fehler sind strukturierte Codes ohne rohe Secrets oder private Koordinaten in Exceptiontexten.

Es werden keine nicht implementierten Tabellen oder Endpunkte des ursprünglichen Gesamtauftrags behauptet. Vollständige Event-Versionierung, eigenständige Quellen-Snapshottabellen und Ollama-Auswahldebugging gehören zur noch offenen Gesamtproduktabnahme.
