"""Bounded sources, existing local router, one persistent leader and restart-safe jobs."""

import asyncio
import json
import time
import uuid
from datetime import date, datetime, timedelta, UTC
from pathlib import Path

from ff_core.parsers import local_datetime
from ff_core.security import PublicFetcher
from ff_probe.config import Settings as ProbeSettings, TZ
from ff_probe.probe import Probe
from ff_probe.calendars import is_lue_calendar
from ff_select.enrich import enrich
from ff_select.grouping import group_offers, category
from ff_select.geocoding import local_coordinate
from ff_select.routing import LocalRouter
from ff_select.venue_coordinates import reuse_venue_coordinates
from ff_select.places import town_for, postcode_center, estimate_route
from ff_select.grouping import normalized
from .state import weekend


def catalog_windows(value, day):
    """Opening windows of a catalogue destination on one day (season aware)."""
    closed = set(value.get("closed_dates", []))
    if day.isoformat() in closed or day.strftime("%m-%d") in closed:
        return []
    for season in value.get("opening_seasons", []):
        if day.month in season.get("months", []):
            return season.get("opening", {}).get(str(day.weekday()), [])
    return value.get("opening", {}).get(str(day.weekday()), [])


def catalog_venue(location, venues):
    """Exact coordinate of a known catalogue venue mentioned in an event location."""
    text = " " + normalized(location or "") + " "
    for names, lat, lon, url in venues:
        for name in names:
            if len(name) >= 8 and " " + name + " " in text:
                return {
                    "lat": lat,
                    "lon": lon,
                    "quality": "catalog_venue",
                    "method": "katalog_ort",
                    "url": url,
                    "evidence": "Veranstaltungsort entspricht einem recherchierten Ausflugsziel",
                }
    return None


class Busy(ValueError):
    pass


def mapped_manifest(directory):
    directory = Path(directory)
    path = directory / "READY.json"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 200000:
        return None
    data = json.loads(path.read_text())
    if data.get("component") != "routing-test-v0.3" or data.get("running_verified") is not True:
        return None
    # Host paths remain inside the mounted routing directory; never follow arbitrary manifest paths.
    work_name = Path(data.get("data_directory", "")).name
    if not work_name.startswith("bounded-") or not all(c.isalnum() or c == "-" for c in work_name):
        return None
    if (directory / work_name).is_symlink():
        return None
    gazetteer = directory / work_name / "addresses.sqlite"
    if not gazetteer.is_symlink() and gazetteer.is_file():
        data["gazetteer_path"] = str(gazetteer)
    else:
        data.pop("gazetteer_path", None)
    return data


class Engine:
    def __init__(self, state, routing_dir, *, fetcher=None, manifest=None, transport=None, seconds=900):
        self.state, self.routing_dir = state, Path(routing_dir)
        self.fetcher, self.manifest, self.transport = fetcher, manifest, transport
        self.seconds = min(3600, max(30, seconds))
        self.task = None
        self.scheduler_task = None
        self.dirty = False
        self.closing = False

    def jobs(self):
        return [dict(r) for r in self.state.db.execute("SELECT * FROM app_jobs ORDER BY started_at DESC LIMIT 20")]

    def start(self, kind="feedback", key=None):
        if key:
            old = self.state.db.execute(
                "SELECT j.* FROM app_job_keys k JOIN app_jobs j ON j.id=k.job_id WHERE k.key=?", (key,)
            ).fetchone()
            if old:
                return {"id": old["id"], "state": old["state"], "kind": old["kind"]}
        if self.task and not self.task.done():
            raise Busy("Eigener Job läuft bereits; kein Doppellauf")
        ident = uuid.uuid4().hex
        self.state.db.execute(
            "INSERT INTO app_jobs VALUES(?,?,'running',?,NULL,NULL,'starting')",
            (ident, kind, datetime.now(UTC).isoformat()),
        )
        if key:
            self.state.db.execute("INSERT INTO app_job_keys VALUES(?,?)", (key, ident))
        self.state.db.commit()
        self.task = asyncio.create_task(self._job(ident, kind))
        return {"id": ident, "state": "running", "kind": kind}

    def request_rerank(self):
        if self.closing:
            return
        if self.task and not self.task.done():
            self.dirty = True
        else:
            self.start("feedback")

    async def _job(self, ident, kind):
        try:
            async with asyncio.timeout(self.seconds):
                if kind in {"collect", "manual", "recheck"} or kind.startswith("source:"):
                    await self.collect(kind.split(":", 1)[1] if kind.startswith("source:") else None)
                if kind != "collect" and not kind.startswith("source:"):
                    await self.route_and_publish(ident)
            self.state.db.execute(
                "UPDATE app_jobs SET state='completed',finished_at=? WHERE id=?", (datetime.now(UTC).isoformat(), ident)
            )
        except asyncio.CancelledError:
            self.state.db.execute(
                "UPDATE app_jobs SET state='interrupted',finished_at=?,error='Job abgebrochen' WHERE id=?",
                (datetime.now(UTC).isoformat(), ident),
            )
            raise
        except Exception as exc:
            # Exception text may contain private coordinates or query bodies; keep only known category.
            self.state.db.execute(
                "UPDATE app_jobs SET state='failed',finished_at=?,error=? WHERE id=?",
                (datetime.now(UTC).isoformat(), type(exc).__name__, ident),
            )
        finally:
            self.state.db.commit()
            if self.dirty and not self.closing:
                self.dirty = False
                asyncio.get_running_loop().call_soon(self.request_rerank)

    async def collect(self, only=None):
        started = time.monotonic()
        db = self.state.db
        sources = [dict(r) for r in db.execute("SELECT * FROM app_sources") if (only is None or r["id"] == only)]
        shared_fetcher = self.fetcher or PublicFetcher(ProbeSettings(self.state.directory / "source-debug"))
        for row in sources:
            source = json.loads(row["data"])
            if not source.get("enabled", True) and only is None:
                continue
            remaining = self.seconds - (time.monotonic() - started)
            if remaining < 5:
                break
            calendar_source = is_lue_calendar(source["url"])
            page_limit = (
                1
                if source.get("max_depth") == 0
                else 20
                if calendar_source
                else min(source.get("max_pages", 8), 20)
            )
            source_seconds = 240 if calendar_source else 150
            settings = ProbeSettings(
                self.state.directory / "source-debug",
                max_pages=page_limit,
                max_total_pages=20,
                max_seconds=min(int(remaining), source_seconds),
                per_source_seconds=min(int(remaining), source_seconds),
            )
            fetcher = shared_fetcher
            probe = Probe(settings, fetcher=fetcher, emit=lambda *_a, **_kw: None, weekend=weekend())
            entry = {"id": source.get("native_id", row["id"]), "title": source["title"], "url": source["url"]}
            if source.get("calendar_urls"):
                entry["calendar_urls"] = source["calendar_urls"]
            try:
                report = await probe.run([entry])
                result = report["sources"][0]
                succeeded = any(p.get("state") == "parsed" for p in result.get("pages", []))
                events = report["events"]
                success = bool(events) or succeeded
                detail = {
                    "counts": report["counts"],
                    "state": result.get("state"),
                    "notes": result.get("notes", []),
                    "events": len(events),
                }
                if events:
                    db.execute(
                        "INSERT INTO app_source_events VALUES(?,?,?) ON CONFLICT(source_id) DO UPDATE SET data=excluded.data,checked_at=excluded.checked_at",
                        (row["id"], json.dumps(events, ensure_ascii=False), report["completed_at"]),
                    )
                db.execute(
                    "UPDATE app_sources SET status=?,last_success=CASE WHEN ? THEN ? ELSE last_success END,last_error=?,details=? WHERE id=?",
                    (
                        "supported" if events else "partial" if success else "failed",
                        success,
                        report["completed_at"],
                        None if success else "Abruf/Extraktion fehlgeschlagen; letzter belegter Stand bleibt erhalten",
                        json.dumps(detail, ensure_ascii=False),
                        row["id"],
                    ),
                )
                db.commit()
            except Exception as exc:
                db.execute(
                    "UPDATE app_sources SET status='failed',last_error=? WHERE id=?",
                    (
                        "Quelle fehlgeschlagen (" + type(exc).__name__ + "); letzter belegter Stand bleibt erhalten",
                        row["id"],
                    ),
                )
                db.commit()

        if only is None:
            records = []
            for row in db.execute("SELECT data FROM app_source_events"):
                records.extend(json.loads(row[0]))
            if records:
                target = weekend()
                items = group_offers(records, target)
                await enrich(items, shared_fetcher, self.state.store, limit=12)
                reuse_venue_coordinates(items)
                if items:
                    value = {"items": items, "week": target.isoformat(), "input": {}, "origin_key": None}
                    db.execute(
                        "INSERT INTO app_drafts VALUES(?,?) ON CONFLICT(week) DO UPDATE SET data=excluded.data",
                        (value["week"], json.dumps(value, ensure_ascii=False, allow_nan=False)),
                    )
                    db.commit()

    async def route_and_publish(self, ident=None):
        state = self.state
        draft = state.db.execute("SELECT data FROM app_drafts ORDER BY week DESC LIMIT 1").fetchone()
        target = state.current_week()
        snapshot = json.loads(draft[0]) if draft else state.snapshot(target)
        target = date.fromisoformat(snapshot["week"])
        # Manual evergreen entries require confirmed per-day opening windows;
        # no assumed opening is generated for an unknown catalogue entry.
        manual_ids = {r[0] for r in state.db.execute("SELECT id FROM app_catalog")}
        snapshot["items"] = [i for i in snapshot["items"] if i["id"] not in manual_ids]
        for row in state.db.execute("SELECT * FROM app_catalog"):
            value = json.loads(row["data"])
            if value.get("season_months") and target.month not in value["season_months"]:
                continue
            occurrences = []
            for day in [target, target + timedelta(days=1)]:
                for window in catalog_windows(value, day):
                    try:
                        start, end = window.split("-")
                        a = local_datetime(day.isoformat() + "T" + start)
                        b = local_datetime(day.isoformat() + "T" + end)
                        if b <= a:
                            continue
                        occurrences.append(
                            {
                                "start": a.isoformat(),
                                "end": b.isoformat(),
                                "time_confirmed": True,
                                "end_time_confirmed": True,
                                "method": "manual_verified_opening",
                                "evidence": value.get("opening_note") or value["evidence"],
                            }
                        )
                    except (ValueError, TypeError):
                        continue
            if not occurrences:
                continue
            snapshot["items"] = [i for i in snapshot["items"] if i["id"] != row["id"]]
            coordinate = (
                {
                    "quality": "source_venue",
                    "lat": value["lat"],
                    "lon": value["lon"],
                    "url": value["url"],
                    "checked_at": row["verified_at"],
                    "method": "manual_admin_evidence",
                }
                if value.get("lat") is not None
                else None
            )
            snapshot["items"].append(
                {
                    "id": row["id"],
                    "title": value["title"],
                    "url": value["url"],
                    "canonical_url": value["url"],
                    "location": value["location"],
                    "category": category(value["title"], value["location"])
                    if value.get("category", "other") == "other"
                    else value["category"],
                    "description": value.get("description", ""),
                    "price": value.get("price", {}),
                    "indoor": value.get("indoor"),
                    "stroller": value.get("stroller"),
                    "season_months": value.get("season_months", []),
                    "offering_type": "destination_candidate",
                    "series_note": "Manuell belegtes Dauerziel; Öffnung aus administrativ hinterlegtem Beleg",
                    "occurrences": occurrences,
                    "periods": [],
                    "all_dates": [],
                    "checked_at": row["verified_at"],
                    "coordinate": coordinate,
                    "warnings": [],
                    "age": {
                        "min_age": value.get("min_age"),
                        "max_age": value.get("max_age"),
                        "adult_only": value.get("child_suitability") == "adult_only",
                        "evidence": value["evidence"],
                    },
                    "date_kind": "concrete",
                    "source_ids": [],
                    "synthetic": value.get("synthetic", False),
                    "catalog": True,
                    "cooldown_key": value.get("cooldown_key") or "other",
                    "opening_note": value.get("opening_note", ""),
                    "access": value.get("access", "opening_hours"),
                    "tags": value.get("tags", []),
                }
            )
        venues = []
        for row in state.db.execute("SELECT data FROM app_catalog"):
            value = json.loads(row[0])
            if value.get("lat") is None:
                continue
            names = [normalized(n) for n in [value["title"], *value.get("venue_names", [])]]
            venues.append((names, value["lat"], value["lon"], value["url"]))
        prefs = state.selection_preferences()
        manifest = self.manifest if self.manifest is not None else mapped_manifest(self.routing_dir)
        if ident:
            state.db.execute("UPDATE app_jobs SET step='routes' WHERE id=?", (ident,))
            state.db.commit()
        router = LocalRouter(
            "http://127.0.0.1:5008", state.store, prefs.origin, manifest=manifest, transport=self.transport
        )
        for item in snapshot["items"]:
            if item.get("season_months") and target.month not in item["season_months"]:
                continue
            coordinate = item.get("coordinate") or {}
            if coordinate.get("lat") is None:
                gazetteer = manifest.get("gazetteer_path") if manifest else None
                point = local_coordinate(gazetteer, item["location"]) if gazetteer else None
                if point and point.get("lat") is not None:
                    point = dict(
                        point, map_timestamp=manifest.get("map_timestamp"), checked_at=manifest.get("prepared_at")
                    )
                else:
                    point = (
                        catalog_venue(item["location"], venues)
                        or (postcode_center(gazetteer, item["location"]) if gazetteer else None)
                        or town_for(item["location"])
                    )
                if point:
                    item["coordinate"] = point
            if manifest or self.transport:
                item["route"] = await router.calculate(item)
            else:
                item["route"] = {
                    "status": "unknown",
                    "ferry": None,
                    "reason": "Verifizierter lokaler Routing-Kartenstand nicht verfügbar",
                }
            if item["route"].get("status") not in {"ok", "stale"} and (item.get("coordinate") or {}).get("lat"):
                estimate = estimate_route(prefs.origin, item["coordinate"], datetime.now(UTC).isoformat())
                if estimate:
                    estimate["router_reason"] = item["route"].get("reason")
                    item["route"] = estimate
            item.setdefault("cost_label", "Eintritt/Kosten unbekannt")
        snapshot["origin_key"] = f"{prefs.origin.source}:{prefs.origin.lat}:{prefs.origin.lon}"
        state.save_snapshot(snapshot)
        state.db.execute("DELETE FROM app_drafts WHERE week=?", (snapshot["week"],))
        state.db.commit()

    def schedule_once(self, now=None):
        now = now or datetime.now(TZ)
        slots = [(0, 7, 0, "collect"), (0, 8, 0, "publish"), (4, 18, 0, "recheck"), (0, 20, 10, "feedback")]
        for day, hour, minute, kind in slots:
            when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            key = f"schedule:{now.date()}:{kind}"
            if kind == "feedback" and not self.state.preferences().rerank_feedback:
                continue
            if (
                now.weekday() == day
                and timedelta(0) <= now - when < timedelta(hours=2)
                and not self.state.db.execute("SELECT key FROM app_schedule WHERE key=?", (key,)).fetchone()
            ):
                try:
                    self.start(kind, key)
                except Busy:
                    continue
                self.state.db.execute("INSERT INTO app_schedule VALUES(?,?)", (key, now.isoformat()))
                self.state.db.commit()

    async def scheduler(self):
        while True:
            self.schedule_once()
            await asyncio.sleep(30)

    async def close(self):
        self.closing = True
        for task in [self.task, self.scheduler_task]:
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
