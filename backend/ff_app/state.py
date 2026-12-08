"""Own WAL database; original testkit is only copied, never modified by this service."""

import copy
import hashlib
import json
import re
import uuid
from datetime import date, datetime, timedelta, UTC
from typing import Literal
from pathlib import Path

from ff_probe.config import TZ
from ff_select.models import Preferences as SelectionPreferences, Origin
from ff_select.ranking import rank_all, diverse
from ff_select.learning import build_profile, summary as learning_summary
from ff_select.store import Store, stamp
from .contracts import Preferences
from .contracts import Price
from .costs import family_cost

DAYS = {"sat": 0, "sun": 1}
MODES: dict[str, Literal["with_child", "without_child", "flexible"]] = {
    "with_child": "with_child",
    "adults": "without_child",
    "flexible": "flexible",
}


def weekend(now=None):
    today = (now or datetime.now(TZ)).date()
    return today + timedelta(days=5 - today.weekday())


def feedback_open(week, now=None):
    cutoff = datetime.combine(week + timedelta(days=2), datetime.min.time(), TZ).replace(hour=20)
    return (now or datetime.now(TZ)) < cutoff


class State:
    def __init__(self, directory, *, demo=False):
        self.directory = Path(directory)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.directory.is_symlink():
            raise ValueError("Datenverzeichnis darf kein Symlink sein")
        if not demo and (self.directory / "DEMO_ONLY").exists():
            raise ValueError("Demo-Daten dürfen nicht produktiv geöffnet werden")
        self.demo = demo
        if demo:
            (self.directory / "DEMO_ONLY").write_text("SYNTHETISCHE TESTDATEN; nicht produktiv verwenden\n")
        self._rank_cache = {}
        self._profile = None
        self.store = Store(self.directory / "auswahl.sqlite")
        self.db = self.store.db
        if self.db.execute("PRAGMA user_version").fetchone()[0] not in {0, 1}:
            raise ValueError("Unbekannte neuere Bedienpaket-Datenbank")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS app_preferences(id INTEGER PRIMARY KEY CHECK(id=1),data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS app_snapshots(week TEXT PRIMARY KEY,data TEXT NOT NULL,published_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS app_drafts(week TEXT PRIMARY KEY,data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS app_items(id TEXT PRIMARY KEY,data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS app_sources(id TEXT PRIMARY KEY,data TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'untested',last_success TEXT,last_error TEXT,details TEXT NOT NULL DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS app_source_events(source_id TEXT PRIMARY KEY,data TEXT NOT NULL,checked_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS app_jobs(id TEXT PRIMARY KEY,kind TEXT NOT NULL,state TEXT NOT NULL,started_at TEXT NOT NULL,finished_at TEXT,error TEXT,step TEXT NOT NULL DEFAULT 'starting');
        CREATE TABLE IF NOT EXISTS app_visit_context(visit_id TEXT PRIMARY KEY REFERENCES visits(id) ON DELETE CASCADE,week TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS app_visit_notes(visit_id TEXT PRIMARY KEY REFERENCES visits(id) ON DELETE CASCADE,note TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS app_feedback(item_id TEXT NOT NULL,kind TEXT NOT NULL,value INTEGER NOT NULL,PRIMARY KEY(item_id,kind));
        CREATE TABLE IF NOT EXISTS app_catalog(id TEXT PRIMARY KEY,data TEXT NOT NULL,verified_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS app_audit(id INTEGER PRIMARY KEY,time TEXT NOT NULL,action TEXT NOT NULL,item_id TEXT);
        CREATE TABLE IF NOT EXISTS app_schedule(key TEXT PRIMARY KEY,at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS app_job_keys(key TEXT PRIMARY KEY,job_id TEXT NOT NULL REFERENCES app_jobs(id));
        PRAGMA user_version=1;
        """)
        self.db.execute(
            "UPDATE app_jobs SET state='interrupted',finished_at=?,error='Dienstneustart; vorheriger Job wird nicht als erfolgreich gemeldet' WHERE state='running'",
            (stamp(),),
        )
        self.db.execute(
            "DELETE FROM app_schedule WHERE key IN (SELECT k.key FROM app_job_keys k JOIN app_jobs j ON j.id=k.job_id WHERE j.state IN ('interrupted','failed'))"
        )
        self.db.execute(
            "DELETE FROM app_job_keys WHERE job_id IN (SELECT id FROM app_jobs WHERE state IN ('interrupted','failed')) AND key LIKE 'schedule:%'"
        )
        self.db.execute("INSERT OR IGNORE INTO app_meta VALUES('instance_id',?)", (uuid.uuid4().hex,))
        if not self.db.execute("SELECT id FROM app_preferences").fetchone():
            self.save_preferences(Preferences())
        self.db.commit()

    @property
    def instance_id(self):
        return self.db.execute("SELECT value FROM app_meta WHERE key='instance_id'").fetchone()[0]

    def preferences(self):
        raw = self.db.execute("SELECT data FROM app_preferences WHERE id=1").fetchone()[0]
        try:
            return Preferences.model_validate_json(raw)
        except ValueError:
            return tolerant_preferences(raw)

    def save_preferences(self, prefs):
        self._rank_cache.clear()
        self._profile = None
        self.db.execute(
            "INSERT INTO app_preferences VALUES(1,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
            (prefs.model_dump_json(),),
        )
        self.db.commit()
        return prefs.model_dump(mode="json")

    def selection_preferences(self, mode=None):
        p = self.preferences()
        children = [m for m in p.members if m.role == "child"]
        child_birth = children[0].birth_date if children else date(2024, 1, 1)
        origin = Origin() if p.home_lat is None else Origin(source="zone.home", lat=p.home_lat, lon=p.home_lon)
        return SelectionPreferences(
            child_birth=child_birth,
            interests=p.interests,
            adult_interests=[p.adult1_interests, p.adult2_interests],
            exclusions=p.exclusions,
            mode=MODES[mode or p.mode],
            origin=origin,
            routing_enabled=True,
            max_minutes=p.max_minutes,
            highlight_minutes=p.highlight_minutes,
            cooldown_days=p.cooldown_days,
            special_events=p.special_events,
            weights={
                "interests": p.weights["fit"],
                "rarity": p.weights["rarity"],
                "visit_gap": p.weights["recency"],
                "season_weather": p.weights["weather"],
                "history": p.weights["history"],
            },
        )

    def audit(self, action, item_id=None):
        self._rank_cache.clear()
        self._profile = None
        self.db.execute("INSERT INTO app_audit(time,action,item_id) VALUES(?,?,?)", (stamp(), action, item_id))
        self.db.commit()

    def import_report(self, report):
        if report.get("mode") != "SELECTION_FROM_LIVE_EXPORT" and not self.demo:
            raise ValueError("Nur echter gekennzeichneter Quellenexport; Demo bleibt getrennt")
        week = date.fromisoformat(report["weekend"])
        if week.weekday() != 5 or not isinstance(report.get("items"), list) or len(report["items"]) > 3000:
            raise ValueError("Ungültiger Wochenexport")
        items = copy.deepcopy(report["items"])
        for item in items:
            if not re.fullmatch(r"[a-f0-9]{24}", item.get("id", "")) or (item.get("synthetic") and not self.demo):
                raise ValueError("Ungültige oder synthetische Angebotskennung")
            from ff_core.models import public_url

            public_url(item["url"])
            for occurrence in item.get("occurrences", []):
                if datetime.fromisoformat(occurrence["start"]).tzinfo is None:
                    raise ValueError("Zeitzone fehlt")
            if (
                not isinstance(item.get("title"), str)
                or len(item["title"]) > 300
                or not isinstance(item.get("location"), str)
            ):
                raise ValueError("Ungültige Angebotsfelder")
            # Public reports deliberately contain no private origin binding. Recalculate via copied cache/provider.
            item["route"] = {
                "status": "unknown",
                "ferry": None,
                "reason": "Pkw-Prüfung für den lokalen Startpunkt ausstehend",
            }
        value = {"items": items, "week": week.isoformat(), "input": report.get("input", {}), "origin_key": None}
        self.save_snapshot(value)
        self.audit("testkit_report_imported")

    def save_snapshot(self, value):
        self._rank_cache.clear()
        self._profile = None
        when = date.fromisoformat(value["week"])
        value["published_days"] = {}
        for day in DAYS:
            value["published_days"][day] = {
                mode: self.select_day(value["items"], when, day, mode, now=None)[0] for mode in MODES
            }
        # Kept for older archive readers: Saturday selection.
        value["published_ready"] = value["published_days"]["sat"]
        value["origin_label"] = self.selection_preferences().origin.label
        for item in value["items"]:
            self.db.execute(
                "INSERT INTO app_items VALUES(?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                (item["id"], json.dumps(item, ensure_ascii=False, allow_nan=False)),
            )
        self.db.execute(
            "INSERT INTO app_snapshots VALUES(?,?,?) ON CONFLICT(week) DO UPDATE SET data=excluded.data,published_at=excluded.published_at",
            (value["week"], json.dumps(value, ensure_ascii=False, allow_nan=False), stamp()),
        )
        self.db.commit()

    def snapshot(self, week):
        row = self.db.execute("SELECT data FROM app_snapshots WHERE week=?", (week.isoformat(),)).fetchone()
        return json.loads(row[0]) if row else {"items": [], "week": week.isoformat(), "input": {}, "origin_key": None}

    def current_week(self):
        row = self.db.execute("SELECT week FROM app_snapshots ORDER BY week DESC LIMIT 1").fetchone()
        candidate = date.fromisoformat(row[0]) if row else weekend()
        return candidate if candidate >= weekend() else weekend()

    def user_state(self, item_id):
        result = self.store.feedback_for(item_id)
        extra = {r[0]: r[1] for r in self.db.execute("SELECT kind,value FROM app_feedback WHERE item_id=?", (item_id,))}
        visits = []
        for visit in result["visits"]:
            context = self.db.execute("SELECT week FROM app_visit_context WHERE visit_id=?", (visit["id"],)).fetchone()
            note = self.db.execute("SELECT note FROM app_visit_notes WHERE visit_id=?", (visit["id"],)).fetchone()
            visits.append(
                {
                    **dict(visit),
                    "date": visit["visited_on"],
                    "note": note[0] if note else "",
                    "week": context[0] if context else None,
                }
            )
        return {
            "saved": bool(result["saved"]),
            "feedback": {"interest": result.get("interest"), "blocked": result.get("blocked"), **extra},
            "visits": visits,
        }

    def item(self, item_id, week=None):
        if week is None:
            known = self.db.execute("SELECT data FROM app_items WHERE id=?", (item_id,)).fetchone()
            if known:
                return json.loads(known[0])
        rows = (
            [self.snapshot(week)]
            if week
            else [json.loads(r[0]) for r in self.db.execute("SELECT data FROM app_snapshots ORDER BY week DESC")]
        )
        for snapshot in rows:
            for item in snapshot["items"]:
                if item["id"] == item_id:
                    return copy.deepcopy(item)
        return None

    # ---------------------------------------------------------------- learning
    def profile(self):
        """Reference points from all your feedback (ratings, reactions, bookmarks)."""
        if getattr(self, "_profile", None) is not None:
            return self._profile
        ids = [
            r[0]
            for r in self.db.execute(
                "SELECT item_id FROM visits UNION SELECT item_id FROM feedback UNION SELECT item_id FROM app_feedback"
            )
        ]
        entries = []
        for ident in ids:
            item = self.item(ident)
            if not item:
                continue
            user = self.user_state(ident)
            entries.append((item, {**user["feedback"], "saved": user["saved"], "visits": user["visits"]}))
        self._profile = build_profile(entries)
        return self._profile

    # ---------------------------------------------------------------- selection
    def fresh(self, item):
        if item.get("catalog"):
            return True
        try:
            checked = datetime.fromisoformat(item.get("checked_at") or "")
        except ValueError:
            return False
        return checked.tzinfo is not None and timedelta(minutes=-5) <= datetime.now(UTC) - checked <= timedelta(
            days=self.preferences().source_max_age_days
        )

    def select_day(self, items, when, day, mode, *, now=None):
        """Rank and pick up to ten offers for one weekend day. Returns (rows, context)."""
        target = when + timedelta(days=DAYS[day])
        todays = day_items(items, target, now)
        prefs = self.selection_preferences(mode)
        key = (
            when.isoformat(),
            day,
            hashlib.sha256("|".join(sorted(i["id"] + str(len(i["occurrences"])) for i in todays)).encode()).hexdigest(),
            datetime.now(UTC).date().isoformat(),
        )
        if key not in self._rank_cache:
            if len(self._rank_cache) > 40:
                self._rank_cache.clear()
            self._rank_cache[key] = rank_all(todays, prefs, target, self.store, self.profile())
        group = self._rank_cache[key][MODES[mode]]
        rows = copy.deepcopy(group["all"])
        byid = {i["id"]: i for i in todays}
        from .weather import adjust

        current = now or datetime.now(TZ)
        for row in rows:
            adjust(row, byid[row["item_id"]], self.preferences(), current)
        stale = [r for r in rows if not self.fresh(byid[r["item_id"]])]
        hidden = [r for r in rows if self.user_state(r["item_id"])["feedback"].get("hidden") == 1]
        skip = {r["item_id"] for r in stale + hidden}
        candidates = [r for r in rows if r["ready"] and r["item_id"] not in skip]
        selected = diverse(candidates, todays)
        excluded = {}
        for r in rows:
            for reason in r["excluded"]:
                excluded[reason] = excluded.get(reason, 0) + 1
        context = {
            "items": todays,
            "byid": byid,
            "group": group,
            "date": target,
            "stale": len(stale),
            "hidden": len(hidden),
            "excluded": excluded,
            "candidates": len(todays),
        }
        return selected, context

    def card(self, item, row=None):
        r = item.get("route") or {}
        route = dict(r)
        if r.get("status") in {"ok", "stale", "estimated"} and r.get("outbound_seconds") is not None:
            route.update(
                outbound_minutes=r["outbound_seconds"] / 60,
                return_minutes=r["return_seconds"] / 60,
                verified_at=r.get("checked_at"),
            )
        occ = item.get("occurrences", [])
        usable = (row or {}).get("usable_starts")
        if usable is not None:
            occ = [o for o in occ if o["start"] in usable] or occ
        price = dict(item.get("price") or {})
        if price.get("evidence"):
            price.setdefault("url", item["url"])
            price.setdefault("verified_at", item.get("detail_checked_at") or item.get("checked_at") or "")
        try:
            price = Price.model_validate(price).model_dump(mode="json")
        except ValueError:
            price = Price().model_dump(mode="json")
        on = datetime.fromisoformat(occ[0]["start"]).date() if occ else self.current_week()
        cost_mode = (row or {}).get("mode", "with_child")
        costs = family_cost(
            price, self.preferences(), on, "adults" if cost_mode == "without_child" else cost_mode, route
        )
        all_days = sorted({o["start"][:10] for o in item.get("all_occurrences", item.get("occurrences", []))})
        return {
            **item,
            "kind": "destination" if item.get("offering_type") == "destination_candidate" else "event",
            "start": occ[0]["start"] if occ else None,
            "end": occ[0].get("end") if occ else None,
            "times": [
                {"start": o["start"], "end": o.get("end"), "confirmed": bool(o.get("time_confirmed"))} for o in occ
            ],
            "all_day": bool(occ and not occ[0].get("time_confirmed")),
            "from_period": bool(occ and occ[0].get("from_period")),
            "weekend_days": all_days,
            "route": route,
            "verified_at": item.get("detail_checked_at") or item.get("checked_at"),
            "reason": (row or {}).get("why", "Belegter Quellenkandidat; Eignung und Komfort prüfen."),
            "flags": list((row or {}).get("flags", [])),
            "warnings": list(item.get("warnings", [])) + list((row or {}).get("uncertainty", [])),
            "scores": (row or {}).get("score_components", {}),
            "score": (row or {}).get("selection_score"),
            "taste": (row or {}).get("taste", 0),
            "sources": [
                {
                    "url": item["url"],
                    "verified_at": item.get("checked_at"),
                    "method": item.get("detail_status", "Quellenexport"),
                    "evidence": "Original-Quellenverweis; keine neue Webseitenbestätigung",
                }
            ],
            "surprise": bool((row or {}).get("surprise")),
            "costs": costs,
            "user": self.user_state(item["id"]),
        }

    def week(self, when, mode="with_child", *, now=None, day=None):
        now = now or datetime.now(TZ)
        day = day if day in DAYS else default_day(when, now)
        target = when + timedelta(days=DAYS[day])
        snapshot = self.snapshot(when)
        items = snapshot["items"]
        counts = {d: len(day_items(items, when + timedelta(days=n), now if when >= weekend(now) else None)) for d, n in DAYS.items()}
        base = {
            "week": when.isoformat(),
            "end": (when + timedelta(days=1)).isoformat(),
            "day": day,
            "date": target.isoformat(),
            "day_counts": counts,
            "mode": mode,
            "feedback_open": feedback_open(when, now),
            "candidate_count": len(items),
            "unverified": [],
        }
        if when < weekend(now):
            byid = {i["id"]: i for i in items}
            published = (snapshot.get("published_days") or {}).get(day)
            if published is None:
                published = snapshot.get("published_ready", {}) if day == "sat" else {}
            cards = []
            for r in published.get(mode, []):
                if r["item_id"] in byid:
                    item = dict(byid[r["item_id"]])
                    item["occurrences"] = [
                        o for o in item.get("occurrences", []) if o["start"][:10] == target.isoformat()
                    ] or item.get("occurrences", [])
                    card = self.card(item, r)
                    card["warnings"].append(
                        "Archiv: damaliger Quellen- und Routenstand am damaligen Startpunkt; keine aktuelle Anreisebestätigung"
                    )
                    cards.append(card)
            return {
                **base,
                "items": cards,
                "diagnostics": {"message": "Archivierte Auswahl mit damaligen Belegen; Feedback bleibt erhalten"},
                "origin_label": snapshot.get("origin_label", "Damaliger Startpunkt"),
            }
        prefs = self.selection_preferences(mode)
        selected, ctx = self.select_day(items, when, day, mode, now=now)
        cards = []
        for row in selected:
            item = dict(ctx["byid"][row["item_id"]])
            full = next((i for i in items if i["id"] == item["id"]), item)
            item["all_occurrences"] = full.get("occurrences", [])
            cards.append(self.card(item, row))
        origin_key = f"{prefs.origin.source}:{prefs.origin.lat}:{prefs.origin.lon}"
        reasons = []
        if snapshot.get("origin_key") != origin_key and items:
            reasons.append("Fahrzeiten stammen noch vom vorherigen Startpunkt; Neuberechnung läuft bzw. „Aus Cache auswählen“")
        if ctx["stale"]:
            reasons.append(f"{ctx['stale']} Angebote aus zu alten Quellenständen nicht gezeigt")
        if not ctx["candidates"]:
            reasons.append(
                "Für diesen Tag liegen keine Termine vor – Quellen neu prüfen oder Ausflugsziele im Katalog ergänzen"
            )
        elif len(cards) < 10:
            reasons.append(f"{len(cards)} von {ctx['candidates']} Terminen an diesem Tag passen nach Eignung, Anfahrt und Vielfalt")
        learned = learning_summary(self.profile())
        return {
            **base,
            "items": cards,
            "published_at": self.db.execute(
                "SELECT published_at FROM app_snapshots WHERE week=?", (when.isoformat(),)
            ).fetchone()[0]
            if items
            else None,
            "diagnostics": {
                "message": "; ".join(reasons),
                "candidates": ctx["candidates"],
                "rejected": ctx["excluded"],
                "review": len(ctx["group"].get("review", [])),
                "weather": "HA-Prognose nur bei belegtem Indoor-/Outdoor-Status; unbekannte Werte bleiben neutral",
            },
            "missing_reasons": reasons,
            "note": ctx["group"]["note"],
            "review_count": len(ctx["group"].get("review", [])),
            "origin_label": prefs.origin.label,
            "learning": learned,
        }


def tolerant_preferences(raw):
    """Read a stored profile from an older/other version without crashing.

    Unknown fields are dropped and fields that no longer validate fall back to their
    defaults; everything else (members, interests, home, weights …) is kept.
    """
    import logging

    try:
        data = json.loads(raw)
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data = {k: v for k, v in data.items() if k in Preferences.model_fields}
    for _ in range(len(Preferences.model_fields) + 1):
        try:
            value = Preferences.model_validate(data)
            logging.getLogger("familienfreizeit").warning("Profil tolerant gelesen; ungültige Felder auf Standard gesetzt")
            return value
        except ValueError as exc:
            errors = getattr(exc, "errors", lambda: [])()
            bad = {e["loc"][0] for e in errors if e.get("loc")}
            if not bad or not bad & set(data):
                break
            for key in bad:
                data.pop(key, None)
    logging.getLogger("familienfreizeit").error("Gespeichertes Profil unlesbar; Standardprofil verwendet")
    return Preferences()


def default_day(when, now):
    """Sunday shows Sunday; every other day starts with Saturday."""
    return "sun" if now.date() == when + timedelta(days=1) else "sat"


def still_relevant(occurrence, now):
    try:
        start = datetime.fromisoformat(occurrence["start"])
    except (KeyError, ValueError):
        return False
    if not occurrence.get("time_confirmed"):
        return True
    end = occurrence.get("end")
    if end and occurrence.get("end_time_confirmed"):
        try:
            return datetime.fromisoformat(end) > now
        except ValueError:
            pass
    # Markets and fairs often list only a start time; keep them visible for a while.
    return start + timedelta(hours=4) > now


def day_items(items, target, now=None):
    """Copies of items reduced to occurrences on one day (still upcoming if that day is today)."""
    result = []
    for item in items:
        occurrences = []
        for o in item.get("occurrences", []):
            try:
                local = datetime.fromisoformat(o["start"]).astimezone(TZ).date()
            except (KeyError, ValueError):
                continue
            if local != target:
                continue
            if now is not None and target == now.date() and not still_relevant(o, now):
                continue
            occurrences.append(o)
        if occurrences:
            result.append({**item, "occurrences": occurrences})
    return result
