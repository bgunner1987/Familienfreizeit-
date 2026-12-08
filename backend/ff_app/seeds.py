"""Bring default sources, researched destinations and new defaults into existing installs.

Runs at every start and is idempotent:
- a default source/destination is added once; if you delete it, it stays deleted;
- a destination you edited yourself is never overwritten by a newer default;
- ranking weights are only migrated if they still equal the old factory default.
"""

import hashlib
import json
from datetime import datetime, UTC
from pathlib import Path

from .contracts import Destination, Preferences, SourceIn

OLD_DEFAULT_WEIGHTS = {"fit": 0.35, "rarity": 0.25, "recency": 0.20, "weather": 0.10, "history": 0.10}


def _meta(s, key, default):
    row = s.db.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def _set_meta(s, key, value):
    s.db.execute(
        "INSERT INTO app_meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def seed_sources(s, root):
    seeded = set(_meta(s, "seeded_sources", []))
    existing = {r[0] for r in s.db.execute("SELECT id FROM app_sources")}
    fresh_install = not existing
    added = 0
    for filename in ["sources.json", "market_sources.json"]:
        path = Path(root) / filename
        if not path.is_file():
            continue
        for source in json.loads(path.read_text()):
            ident = hashlib.sha256(source["url"].encode()).hexdigest()[:24]
            if ident in seeded and not fresh_install:
                continue
            seeded.add(ident)
            if ident in existing:
                continue
            data = SourceIn(
                title=source["title"],
                url=source["url"],
                max_pages=source.get("max_pages", 8),
                enabled=source.get("enabled", True),
            ).model_dump(mode="json")
            data.update(native_id=source["id"], calendar_urls=source.get("calendar_urls", []))
            if source.get("note"):
                data["note"] = source["note"]
            s.db.execute(
                "INSERT OR IGNORE INTO app_sources(id,data) VALUES(?,?)", (ident, json.dumps(data, ensure_ascii=False))
            )
            added += 1
    _set_meta(s, "seeded_sources", sorted(seeded))
    return added


def seed_destinations(s, root):
    path = Path(root) / "destinations.json"
    if not path.is_file():
        return 0
    seeded = _meta(s, "seeded_catalog", {})
    changed = 0
    for raw in json.loads(path.read_text()):
        value = Destination.model_validate({k: v for k, v in raw.items() if not k.startswith("_")})
        ident = hashlib.sha256((value.url + "|" + value.title).encode()).hexdigest()[:24]
        body = value.model_dump_json()
        row = s.db.execute("SELECT data FROM app_catalog WHERE id=?", (ident,)).fetchone()
        if row is None:
            if ident in seeded:
                continue  # deleted by you earlier
        elif digest(row[0]) != seeded.get(ident):
            continue  # edited by you; keep your version
        elif row[0] == body:
            continue
        s.db.execute(
            "INSERT INTO app_catalog VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,verified_at=excluded.verified_at",
            (ident, body, raw.get("_checked", datetime.now(UTC).isoformat())),
        )
        seeded[ident] = digest(body)
        changed += 1
    _set_meta(s, "seeded_catalog", seeded)
    return changed


def migrate_preferences(s):
    prefs = s.preferences()
    if all(abs(prefs.weights.get(k, -1) - v) < 1e-9 for k, v in OLD_DEFAULT_WEIGHTS.items()):
        data = prefs.model_dump(mode="json")
        data["weights"] = Preferences().weights
        s.save_preferences(Preferences.model_validate(data))
        return True
    return False


def apply(s, root):
    """Run every step independently; a failing step is logged, never fatal for the service."""
    import logging

    result, errors = {}, {}
    for name, step in [
        ("sources", lambda: seed_sources(s, root)),
        ("destinations", lambda: seed_destinations(s, root)),
        ("weights", lambda: migrate_preferences(s)),
    ]:
        try:
            result[name] = step()
            s.db.commit()
        except Exception as exc:  # noqa: BLE001 - startup must survive unexpected stored data
            s.db.rollback()
            result[name] = 0 if name != "weights" else False
            errors[name] = f"{type(exc).__name__}: {exc}"[:500]
            logging.getLogger("familienfreizeit").exception("Übernahme '%s' fehlgeschlagen", name)
    _set_meta(s, "seed_errors", errors)
    s.db.commit()
    return result
