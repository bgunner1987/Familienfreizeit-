"""Separate persistent test database, no access to production application data."""

import hashlib
import json
import sqlite3
from datetime import datetime, UTC
from pathlib import Path


def stamp():
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("Testdatenbank darf kein Symlink sein")
        self.db = sqlite3.connect(path, timeout=15)
        path.chmod(0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=15000")
        known = self.db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_version'"
        ).fetchone()
        if known and self.db.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] != 1:
            self.db.close()
            raise ValueError("Unbekannte neuere Testdatenbank-Version; keine automatische Änderung")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS schema_version(version INTEGER PRIMARY KEY);
        INSERT OR IGNORE INTO schema_version VALUES(1);
        CREATE TABLE IF NOT EXISTS details(url TEXT PRIMARY KEY, data TEXT NOT NULL, checked_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS routes(cache_key TEXT PRIMARY KEY, data TEXT NOT NULL, checked_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS markets(cache_key TEXT PRIMARY KEY, data TEXT NOT NULL, checked_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, started_at TEXT NOT NULL, completed_at TEXT, data TEXT);
        CREATE TABLE IF NOT EXISTS hints(id TEXT PRIMARY KEY, data TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS visits(id TEXT PRIMARY KEY, item_id TEXT NOT NULL, visited_on TEXT NOT NULL, soon INTEGER NOT NULL DEFAULT 0, UNIQUE(item_id,visited_on));
        CREATE TABLE IF NOT EXISTS ratings(visit_id TEXT PRIMARY KEY REFERENCES visits(id) ON DELETE CASCADE, stars INTEGER NOT NULL CHECK(stars BETWEEN 1 AND 5));
        CREATE TABLE IF NOT EXISTS feedback(item_id TEXT PRIMARY KEY, saved INTEGER NOT NULL DEFAULT 0, interest INTEGER CHECK(interest IN (-1,0,1)), blocked INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '');
        """)
        if self.db.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] != 1:
            raise ValueError("Unbekannte neuere Testdatenbank-Version; keine automatische Änderung")
        self.db.commit()

    def close(self):
        self.db.close()

    def cached(self, table, key):
        column = {"details": "url", "routes": "cache_key", "markets": "cache_key"}[table]
        row = self.db.execute(f"SELECT data,checked_at FROM {table} WHERE {column}=?", (key,)).fetchone()
        return {"data": json.loads(row["data"]), "checked_at": row["checked_at"]} if row else None

    def cache(self, table, key, value, checked_at=None):
        column = {"details": "url", "routes": "cache_key", "markets": "cache_key"}[table]
        self.db.execute(
            f"INSERT INTO {table} VALUES(?,?,?) ON CONFLICT({column}) DO UPDATE SET data=excluded.data,checked_at=excluded.checked_at",
            (key, json.dumps(value, ensure_ascii=False, allow_nan=False), checked_at or stamp()),
        )
        self.db.commit()

    def feedback_for(self, item_id):
        row = self.db.execute("SELECT * FROM feedback WHERE item_id=?", (item_id,)).fetchone()
        result = dict(row) if row else {"saved": 0, "interest": 0, "blocked": 0, "note": ""}
        visits = self.db.execute(
            "SELECT v.*,r.stars FROM visits v LEFT JOIN ratings r ON r.visit_id=v.id WHERE item_id=? ORDER BY visited_on DESC",
            (item_id,),
        ).fetchall()
        result["visits"] = [dict(v) for v in visits]
        return result

    def set_feedback(self, item_id, *, saved=None, interest=None, blocked=None, note=None):
        old = self.feedback_for(item_id)
        new = {k: old.get(k, 0) for k in ["saved", "interest", "blocked", "note"]}
        for key, value in {"saved": saved, "interest": interest, "blocked": blocked, "note": note}.items():
            if value is not None:
                new[key] = value
        self.db.execute(
            "INSERT INTO feedback VALUES(?,?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET saved=excluded.saved,interest=excluded.interest,blocked=excluded.blocked,note=excluded.note",
            (item_id, int(bool(new["saved"])), new["interest"], int(bool(new["blocked"])), str(new["note"])[:500]),
        )
        self.db.commit()

    def visit(self, item_id, visited_on, *, stars=None, soon=False):
        from datetime import date

        date.fromisoformat(visited_on)
        ident = hashlib.sha256((item_id + "|" + visited_on).encode()).hexdigest()[:24]
        with self.db:
            self.db.execute(
                "INSERT INTO visits VALUES(?,?,?,?) ON CONFLICT(item_id,visited_on) DO UPDATE SET soon=excluded.soon",
                (ident, item_id, visited_on, int(soon)),
            )
            if stars is not None:
                self.db.execute(
                    "INSERT INTO ratings VALUES(?,?) ON CONFLICT(visit_id) DO UPDATE SET stars=excluded.stars",
                    (ident, stars),
                )
        return ident

    def remove_rating(self, visit_id):
        with self.db:
            self.db.execute("DELETE FROM ratings WHERE visit_id=?", (visit_id,))

    def backup(self, target):
        dest = sqlite3.connect(target)
        try:
            self.db.backup(dest)
        finally:
            dest.close()
