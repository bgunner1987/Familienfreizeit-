"""Authenticated LAN API for the HA-owned WebSocket bridge; no CORS browser access."""

import asyncio
import fcntl
import hashlib
import hmac
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, UTC
from pathlib import Path

from aiohttp import web
from pydantic import ValidationError

from ff_core.security import validate_url, SourceError
from ff_probe.config import TZ
from ff_select.models import Preferences as OldPreferences
from . import __version__
from .contracts import Preferences, SourceIn, BookmarkIn, FeedbackIn, VisitIn, RatingIn, RefreshIn, Destination
from .engine import Engine, Busy
from .state import State, MODES, feedback_open

KEY = web.AppKey("familienfreizeit", dict)


class APIError(ValueError):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


def feedback_token(secret):
    return hmac.new(secret.encode(), b"familienfreizeit-feedback-v1", hashlib.sha256).hexdigest()


@web.middleware
async def errors(request, handler):
    try:
        result = await handler(request)
    except APIError as exc:
        result = web.json_response({"error": exc.code, "message": exc.message}, status=exc.status)
    except ValidationError as exc:
        result = web.json_response(
            {
                "error": "validation",
                "message": "Eingaben ungültig",
                "fields": [".".join(map(str, e["loc"])) for e in exc.errors()],
            },
            status=422,
        )
    except Busy:
        result = web.json_response({"error": "busy", "message": "Ein eigener Job läuft bereits"}, status=409)
    except sqlite3.IntegrityError:
        state(request).db.rollback()
        result = web.json_response({"error": "conflict", "message": "Doppelte oder widersprüchliche Daten"}, status=409)
    except SourceError:
        result = web.json_response(
            {"error": "unsafe_source", "message": "Keine sicher öffentliche Quelladresse"}, status=422
        )
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        result = web.json_response(
            {"error": "invalid_data", "message": "Ungültige Eingaben oder fehlende Pflichtfelder"}, status=422
        )
    except web.HTTPException as exc:
        result = web.json_response({"error": "http_error", "message": exc.reason}, status=exc.status)
    except Exception:
        result = web.json_response(
            {"error": "internal_error", "message": "Interner Fehler; Diagnose ohne Secrets prüfen"}, status=500
        )
    result.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
        }
    )
    return result


@web.middleware
async def auth(request, handler):
    secret = request.app[KEY]["secret"]
    header = request.headers.get("Authorization", "")
    token = header[7:] if header.startswith("Bearer ") else ""
    if hmac.compare_digest(token, secret):
        request["role"] = "admin"
    elif hmac.compare_digest(token, feedback_token(secret)):
        request["role"] = "user"
    else:
        raise APIError(401, "unauthorized", "Authentifizierung erforderlich")
    return await handler(request)


def admin(request):
    if request["role"] != "admin":
        raise APIError(403, "admin_required", "HA-Administrator erforderlich")


def state(request):
    return request.app[KEY]["state"]


def item(request):
    value = state(request).item(request.match_info["id"])
    if not value:
        raise APIError(404, "not_found", "Angebot nicht gefunden")
    return value


def check_week(request, week, item_id=None):
    if request["role"] == "admin":
        return
    if week is None or week.weekday() != 5:
        raise APIError(422, "week_required", "Samstagsdatum erforderlich")
    if not feedback_open(week):
        raise APIError(423, "archive_locked", "Feedback seit Montag 20:00 geschlossen; Admin kann korrigieren")
    if item_id and not state(request).item(item_id, week):
        raise APIError(403, "wrong_week", "Angebot gehört nicht zu diesem Wochenende")


def check_visit(request, visit_id):
    s = state(request)
    row = s.db.execute("SELECT week FROM app_visit_context WHERE visit_id=?", (visit_id,)).fetchone()
    if row:
        check_week(request, date.fromisoformat(row[0]))
    elif request["role"] != "admin":
        raise APIError(403, "legacy_visit", "Besuch ohne ursprünglichen Wochenkontext nur administrativ korrigieren")


async def health(request):
    s = state(request)
    return web.json_response({"status": "ok", "version": __version__, "api_version": 1, "instance_id": s.instance_id})


async def status(request):
    s = state(request)
    engine = request.app[KEY]["engine"]
    last = s.db.execute("SELECT max(published_at) FROM app_snapshots").fetchone()[0]
    return web.json_response(
        {
            "version": __version__,
            "demo": s.demo,
            "ai": "Regelbasiert; Jetson nicht verbunden",
            "scheduler": request.app[KEY]["scheduler"],
            "jobs": engine.jobs(),
            "items": len(s.snapshot(s.current_week())["items"]),
            "source_count": s.db.execute("SELECT COUNT(*) FROM app_sources").fetchone()[0],
            "source_errors": s.db.execute("SELECT COUNT(*) FROM app_sources WHERE last_error IS NOT NULL").fetchone()[
                0
            ],
            "home": "configured" if s.preferences().home_lat is not None else "approximate",
            "vehicle": s.preferences().vehicle,
            "routing": "Lokales OSRM",
            "last_publication": last,
        }
    )


async def preferences(request):
    admin(request)
    s = state(request)
    if request.method == "GET":
        return web.json_response(s.preferences().model_dump(mode="json"))
    p = Preferences.model_validate(await request.json())
    if p.routing_provider != "osrm":
        raise APIError(
            422, "unsupported_provider", "Dieses Bedienpaket verwendet den verifizierten lokalen OSRM-Router"
        )
    before = s.selection_preferences().origin
    result = s.save_preferences(p)
    s.audit("preferences_changed")
    if before != s.selection_preferences().origin:
        request.app[KEY]["engine"].request_rerank()
    return web.json_response(result)


async def context(request):
    admin(request)
    s = state(request)
    data = await request.json()
    allowed = {"home_lat", "home_lon", "home_label", "weather", "weather_updated", "weather_source"}
    if not isinstance(data, dict) or set(data) - allowed:
        raise APIError(422, "invalid_context", "Unbekannte Kontextfelder")
    before = s.selection_preferences().origin
    prefs = Preferences.model_validate({**s.preferences().model_dump(mode="json"), **data})
    s.save_preferences(prefs)
    if before != s.selection_preferences().origin:
        request.app[KEY]["engine"].request_rerank()
    return web.json_response({"status": "ok"})


async def week(request):
    s = state(request)
    when = s.current_week()
    if request.match_info.get("which") == "previous-week":
        when -= timedelta(days=7)
    if request.query.get("week"):
        when = date.fromisoformat(request.query["week"])
    mode = request.query.get("mode", s.preferences().mode)
    if mode not in MODES or when.weekday() != 5:
        raise APIError(422, "invalid_week_mode", "Ungültige Woche oder Begleitung")
    day = request.query.get("day") or None
    if day not in {None, "sat", "sun"}:
        raise APIError(422, "invalid_day", "Tag muss sat oder sun sein")
    return web.json_response(s.week(when, mode, day=day))


async def archive(request):
    offset = max(0, min(10000, int(request.query.get("offset", 0))))
    limit = max(1, min(100, int(request.query.get("limit", 30))))
    rows = [
        dict(r)
        for r in state(request).db.execute(
            "SELECT week,published_at FROM app_snapshots ORDER BY week DESC LIMIT ? OFFSET ?", (limit, offset)
        )
    ]
    return web.json_response({"weeks": rows, "offset": offset, "limit": limit})


async def details(request):
    mode = request.query.get("mode", state(request).preferences().mode)
    if mode not in MODES:
        raise APIError(422, "invalid_mode", "Ungültige Begleitung")
    s = state(request)
    when = date.fromisoformat(request.query["week"]) if request.query.get("week") else s.current_week()
    value = s.item(request.match_info["id"], when) or item(request)
    from ff_select.ranking import evaluate
    from .state import DAYS

    day = request.query.get("day") if request.query.get("day") in DAYS else "sat"
    target = when + timedelta(days=DAYS[day])
    full = value
    todays = [o for o in value.get("occurrences", []) if o["start"][:10] == target.isoformat()]
    if todays:
        value = {**value, "occurrences": todays}
    row = evaluate(
        value, s.selection_preferences(mode), MODES[mode], target, s.store.feedback_for(value["id"]), s.profile()
    )
    from .weather import adjust

    adjust(row, value, s.preferences(), datetime.now(TZ))
    return web.json_response(s.card({**value, "all_occurrences": full.get("occurrences", [])}, row))


async def history(request):
    s = state(request)
    offset = max(0, min(10000, int(request.query.get("offset", 0))))
    ids = [
        r[0]
        for r in s.db.execute(
            "SELECT DISTINCT item_id FROM (SELECT item_id FROM visits UNION SELECT item_id FROM feedback) ORDER BY item_id LIMIT 100 OFFSET ?",
            (offset,),
        )
    ]
    return web.json_response({"items": [s.card(i) for ident in ids if (i := s.item(ident))], "offset": offset})


async def bookmark(request):
    i = item(request)
    body = BookmarkIn.model_validate(await request.json())
    s = state(request)
    s.store.set_feedback(i["id"], saved=body.saved)
    s.audit("bookmark", i["id"])
    return web.json_response({"saved": body.saved})


async def feedback(request):
    i = item(request)
    body = FeedbackIn.model_validate(await request.json())
    s = state(request)
    if body.kind == "interest":
        check_week(request, body.week, i["id"])
    s.db.execute(
        "INSERT INTO app_feedback VALUES(?,?,?) ON CONFLICT(item_id,kind) DO UPDATE SET value=excluded.value",
        (i["id"], body.kind, body.value),
    )
    if body.kind == "interest":
        s.store.set_feedback(i["id"], interest=body.value)
    if body.kind == "blocked":
        s.store.set_feedback(i["id"], blocked=body.value == 1)
    if body.kind == "soon":
        s.db.execute(
            "UPDATE visits SET soon=? WHERE id=(SELECT id FROM visits WHERE item_id=? ORDER BY visited_on DESC LIMIT 1)",
            (int(body.value == 1), i["id"]),
        )
    s.audit("feedback", i["id"])
    return web.json_response({"status": "saved"})


async def visit(request):
    i = item(request)
    s = state(request)
    if request.method == "DELETE":
        admin(request)
        vid = request.query.get("visit_id", "")
        s.db.execute("DELETE FROM visits WHERE id=? AND item_id=?", (vid, i["id"]))
        s.db.commit()
        s.audit("visit_deleted", i["id"])
        return web.json_response({"deleted": True})
    body = VisitIn.model_validate(await request.json())
    check_week(request, body.week, i["id"])
    if body.date > datetime.now(TZ).date():
        raise APIError(422, "future_visit", "Besuch darf nicht in der Zukunft liegen")
    ident = body.id or hashlib.sha256((i["id"] + "|" + body.date.isoformat()).encode()).hexdigest()[:24]
    old = s.db.execute("SELECT item_id FROM visits WHERE id=?", (ident,)).fetchone()
    if old:
        if old[0] != i["id"]:
            raise APIError(409, "visit_conflict", "Besuch gehört zu anderem Angebot")
        check_visit(request, ident)
        s.db.execute("UPDATE visits SET visited_on=? WHERE id=?", (body.date.isoformat(), ident))
    else:
        if body.id:
            raise APIError(404, "visit_missing", "Besuch nicht gefunden")
        s.store.visit(i["id"], body.date.isoformat(), soon=s.user_state(i["id"])["feedback"].get("soon") == 1)
        if body.week:
            s.db.execute("INSERT INTO app_visit_context VALUES(?,?)", (ident, body.week.isoformat()))
    s.db.execute(
        "INSERT INTO app_visit_notes VALUES(?,?) ON CONFLICT(visit_id) DO UPDATE SET note=excluded.note",
        (ident, body.note),
    )
    s.db.commit()
    s.audit("visit", i["id"])
    return web.json_response({"id": ident, "date": body.date.isoformat()}, status=201)


async def rating(request):
    i = item(request)
    s = state(request)
    body = RatingIn.model_validate(await request.json())
    check_week(request, body.week, i["id"])
    if not s.db.execute("SELECT id FROM visits WHERE id=? AND item_id=?", (body.visit_id, i["id"])).fetchone():
        raise APIError(404, "visit_missing", "Bitte zuerst Besuch speichern")
    check_visit(request, body.visit_id)
    if body.stars is None:
        s.store.remove_rating(body.visit_id)
    else:
        s.db.execute(
            "INSERT INTO ratings VALUES(?,?) ON CONFLICT(visit_id) DO UPDATE SET stars=excluded.stars",
            (body.visit_id, body.stars),
        )
    s.db.commit()
    s.audit("rating", i["id"])
    return web.json_response({"stars": body.stars})


def source_rows(s):
    return [
        {
            "id": r["id"],
            **{k: v for k, v in json.loads(r["data"]).items() if k not in {"native_id", "calendar_urls"}},
            "status": r["status"],
            "last_success": r["last_success"],
            "last_error": r["last_error"],
            "last_count": json.loads(r["details"]).get("events", 0),
            "diagnostics": json.loads(r["details"]),
        }
        for r in s.db.execute("SELECT * FROM app_sources")
    ]


async def sources(request):
    admin(request)
    s = state(request)
    ident = request.match_info.get("id")
    old = s.db.execute("SELECT * FROM app_sources WHERE id=?", (ident,)).fetchone() if ident else None
    if ident and not old:
        raise APIError(404, "not_found", "Quelle nicht gefunden")
    if request.method == "GET":
        if ident:
            return web.json_response(next(r for r in source_rows(s) if r["id"] == ident))
        return web.json_response({"sources": source_rows(s)})
    if request.method == "DELETE":
        s.db.execute("DELETE FROM app_sources WHERE id=?", (ident,))
        s.db.commit()
        s.audit("source_deleted", ident)
        return web.json_response({"deleted": True})
    body = SourceIn.model_validate(await request.json())
    if body.max_depth > 1:
        raise APIError(
            422, "depth_limit", "Dieser Quellenleser unterstützt Startseite plus begrenzte Detailseiten (Tiefe 0–1)"
        )
    await validate_url(body.url)
    ident = ident or hashlib.sha256((body.url + datetime.now(UTC).isoformat()).encode()).hexdigest()[:24]
    data = body.model_dump(mode="json")
    if old:
        previous = json.loads(old["data"])
        if previous["url"] == data["url"]:
            for key in ["native_id", "calendar_urls"]:
                if key in previous:
                    data[key] = previous[key]
    s.db.execute(
        "INSERT INTO app_sources(id,data) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
        (ident, json.dumps(data, ensure_ascii=False)),
    )
    s.db.commit()
    s.audit("source_saved", ident)
    return web.json_response({"id": ident, **body.model_dump(mode="json")}, status=200 if old else 201)


async def source_test(request):
    admin(request)
    ident = request.match_info["id"]
    if not state(request).db.execute("SELECT id FROM app_sources WHERE id=?", (ident,)).fetchone():
        raise APIError(404, "not_found", "Quelle nicht gefunden")
    return web.json_response(request.app[KEY]["engine"].start("source:" + ident), status=202)


async def refresh(request):
    admin(request)
    body = RefreshIn.model_validate(await request.json())
    key = request.headers.get("X-Idempotency-Key")
    if key and not re.fullmatch(r"[a-zA-Z0-9:_-]{8,120}", key):
        raise APIError(422, "idempotency_key", "Ungültiger Idempotenzschlüssel")
    return web.json_response(request.app[KEY]["engine"].start(body.kind, key), status=202)


async def jobs(request):
    return web.json_response({"jobs": request.app[KEY]["engine"].jobs()})


async def diagnostics(request):
    admin(request)
    s = state(request)
    return web.json_response(
        {
            "version": __version__,
            "schema": 1,
            "ai": "not_connected",
            "counts": {
                k: s.db.execute(f"SELECT COUNT(*) FROM {k}").fetchone()[0]
                for k in ["app_sources", "app_snapshots", "visits", "ratings"]
            },
            "jobs": [
                {k: r[k] for k in ["id", "kind", "state", "started_at", "finished_at"]}
                for r in request.app[KEY]["engine"].jobs()
            ],
        }
    )


async def catalog(request):
    admin(request)
    s = state(request)
    if request.method == "GET":
        return web.json_response(
            {
                "items": [
                    {**json.loads(r["data"]), "id": r["id"], "kind": "destination", "verified_at": r["verified_at"]}
                    for r in s.db.execute("SELECT * FROM app_catalog")
                ]
            }
        )
    value = Destination.model_validate(await request.json())
    if value.synthetic and not s.demo:
        raise APIError(422, "synthetic_forbidden", "Testdaten nur in isolierter Demo")
    await validate_url(value.url)
    ident = request.match_info.get("id") or hashlib.sha256((value.url + "|" + value.title).encode()).hexdigest()[:24]
    if request.method == "PUT" and not s.db.execute("SELECT id FROM app_catalog WHERE id=?", (ident,)).fetchone():
        raise APIError(404, "not_found", "Dauerziel nicht gefunden")
    s.db.execute(
        "INSERT INTO app_catalog VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,verified_at=excluded.verified_at",
        (ident, value.model_dump_json(), datetime.now(UTC).isoformat()),
    )
    s.db.commit()
    s.audit("destination", ident)
    request.app[KEY]["engine"].request_rerank()
    return web.json_response({"id": ident}, status=201)


def create_app(
    directory, secret, *, routing_dir, fetcher=None, transport=None, manifest=None, scheduler=True, demo=False
):
    if len(secret) < 32:
        raise ValueError("Lokales Secret mit mindestens 32 Zeichen erforderlich")
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    lockpath = directory / "service.lock"
    if lockpath.is_symlink():
        raise ValueError("Unsicherer Dienst-Lock")
    lock = lockpath.open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise ValueError("Eigener Dienst mit dieser Datenbank läuft bereits") from None
    if directory.is_symlink():
        lock.close()
        raise ValueError("Datenpfad darf kein Symlink sein")
    try:
        s = State(directory, demo=demo)
    except Exception:
        lock.close()
        raise
    engine = Engine(s, routing_dir, fetcher=fetcher, transport=transport, manifest=manifest)
    seed = s.directory / "IMPORT_REPORT.json"
    if seed.is_file() and not s.db.execute("SELECT week FROM app_snapshots").fetchone():
        if seed.is_symlink() or seed.stat().st_size > 2_000_000:
            raise ValueError("Unsicherer Import")
        s.import_report(json.loads(seed.read_text()))
    prefs_file = s.directory / "IMPORT_SETTINGS.json"
    if prefs_file.is_file() and not s.db.execute("SELECT key FROM app_meta WHERE key='settings_imported'").fetchone():
        if prefs_file.is_symlink() or prefs_file.stat().st_size > 50000:
            raise ValueError("Unsicherer Profilimport")
        old = OldPreferences.model_validate_json(prefs_file.read_text())
        current = s.preferences().model_dump(mode="json")
        current.update(
            interests=old.interests,
            adult1_interests=old.adult_interests[0],
            adult2_interests=old.adult_interests[1],
            exclusions=old.exclusions,
            cooldown_days=old.cooldown_days,
            special_events=old.special_events,
            mode="adults" if old.mode == "without_child" else old.mode,
        )
        total = sum(old.weights.values())
        current["weights"] = {
            "fit": old.weights["interests"] / total,
            "rarity": old.weights["rarity"] / total,
            "recency": old.weights["visit_gap"] / total,
            "weather": old.weights["season_weather"] / total,
            "history": old.weights["history"] / total,
        }
        for idx, year in enumerate(old.adult_birth_years):
            current["members"][idx]["birth_date"] = f"{year}-01-01"
        current["members"][2]["birth_date"] = old.child_birth.isoformat()
        if old.origin.source != "bleckede_approx":
            current.update(home_lat=old.origin.lat, home_lon=old.origin.lon)
        s.save_preferences(Preferences.model_validate(current))
        s.db.execute("INSERT INTO app_meta VALUES('settings_imported','1')")
        s.db.commit()
    from . import seeds

    seeds.apply(s, Path(__file__).resolve().parents[1])
    app = web.Application(middlewares=[errors, auth], client_max_size=65536)
    app[KEY] = {"state": s, "engine": engine, "secret": secret, "scheduler": scheduler, "lock": lock}
    prefix = "/api/v1"
    for method, path, handler in [
        ("GET", "/health", health),
        ("GET", "/status", status),
        ("GET", "/preferences", preferences),
        ("PUT", "/preferences", preferences),
        ("PUT", "/context", context),
        ("GET", "/{which:current-week|previous-week|recommendations}", week),
        ("GET", "/archive", archive),
        ("GET", "/history", history),
        ("GET", "/item-details/{id}", details),
        ("PUT", "/items/{id}/bookmark", bookmark),
        ("PUT", "/items/{id}/feedback", feedback),
        ("POST", "/items/{id}/visit", visit),
        ("DELETE", "/items/{id}/visit", visit),
        ("PUT", "/items/{id}/rating", rating),
        ("GET", "/sources", sources),
        ("POST", "/sources", sources),
        ("GET", "/sources/{id}", sources),
        ("PUT", "/sources/{id}", sources),
        ("DELETE", "/sources/{id}", sources),
        ("POST", "/sources/{id}/test", source_test),
        ("POST", "/refresh", refresh),
        ("GET", "/job/status", jobs),
        ("GET", "/diagnostics", diagnostics),
        ("GET", "/catalog", catalog),
        ("POST", "/catalog", catalog),
        ("PUT", "/catalog/{id}", catalog),
    ]:
        app.router.add_route(method, prefix + path, handler)

    async def startup(app):
        engine.request_rerank()
        if scheduler:
            engine.scheduler_task = asyncio.create_task(engine.scheduler())

    async def cleanup(app):
        await engine.close()
        s.store.close()
        lock.close()

    app.on_startup.append(startup)
    app.on_cleanup.append(cleanup)
    return app
