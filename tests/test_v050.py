"""0.5.0: Sunday, per-day calendar, soft filters, learning, destinations and seeds.

Runs without network and without pytest-asyncio (asyncio.run is used directly).
"""

import asyncio
import hashlib
import json
import re
from datetime import date, datetime, timedelta, UTC
from pathlib import Path

import pytest

from ff_app import seeds
from ff_app import state as state_module
from ff_app.contracts import Destination, Preferences
from ff_app.costs import family_cost
from ff_app.engine import Engine, catalog_windows
from ff_app.state import State, day_items, default_day
from ff_probe.calendars import LUE_ROOT
from ff_probe.config import Settings, TZ
from ff_probe.probe import Probe
from ff_select.grouping import group_offers, category
from ff_select.learning import build_profile, affinity
from ff_select.places import north_of_elbe, town_for, estimate_route
from ff_select.models import Origin

ROOT = Path(__file__).resolve().parents[1]
SAT = date(2026, 11, 28)
SUN = SAT + timedelta(days=1)


@pytest.fixture
def state(tmp_path):
    value = State(tmp_path / "data", demo=True)
    yield value
    value.store.close()


def item(i, day, title, *, route="ok", location=None, seconds=1200):
    ident = hashlib.sha256(f"{i}|{title}".encode()).hexdigest()[:24]
    start = datetime.combine(day, datetime.min.time(), TZ).replace(hour=14)
    now = datetime.now(UTC).isoformat()
    routes = {
        "ok": {"status": "ok", "ferry": False, "checked_at": now, "outbound_seconds": seconds, "return_seconds": seconds, "roundtrip_km": 30},
        "estimated": {"status": "estimated", "outbound_seconds": seconds, "return_seconds": seconds, "roundtrip_km": 40, "checked_at": now, "approximate": True},
        "unknown": {"status": "unknown", "ferry": None, "reason": "keine Koordinate"},
    }
    return {
        "id": ident,
        "title": title,
        "url": f"https://example.org/e/{i}",
        "canonical_url": f"https://example.org/e/{i}",
        "location": location or f"Ort {i}, 21335 Lüneburg",
        "category": category(title),
        "occurrences": [{"start": start.isoformat(), "end": None, "time_confirmed": True}],
        "periods": [],
        "offering_type": "event",
        "series_note": "x",
        "checked_at": now,
        "warnings": [],
        "route": routes[route],
    }


def publish(state, items):
    prefs = state.selection_preferences()
    state.save_snapshot(
        {"items": items, "week": SAT.isoformat(), "input": {}, "origin_key": f"{prefs.origin.source}:{prefs.origin.lat}:{prefs.origin.lon}"}
    )


def at(monkeypatch, now):
    original = state_module.weekend
    monkeypatch.setattr(state_module, "weekend", lambda value=None: original(now))


def test_sunday_gets_its_own_ten_suggestions(state, monkeypatch):
    titles = ["Konzert", "Flohmarkt", "Museum Führung", "Naturführung", "Theater", "Weihnachtsmarkt", "Lesung", "Fest"]
    items = [item(i, SAT, f"{titles[i % 8]} Sa {i}") for i in range(40)]
    items += [item(i, SUN, f"{titles[i % 8]} So {i}") for i in range(40, 52)]
    publish(state, items)
    sunday = datetime(2026, 11, 29, 10, tzinfo=TZ)
    at(monkeypatch, sunday)
    week = state.week(SAT, "with_child", now=sunday)
    assert week["day"] == "sun"
    assert len(week["items"]) == 10  # was 1 in 0.4.0
    assert all(card["start"][:10] == SUN.isoformat() for card in week["items"])
    saturday = state.week(SAT, "with_child", now=sunday, day="sat")
    assert all(card["start"][:10] == SAT.isoformat() for card in saturday["items"])
    assert week["day_counts"] == {"sat": 40, "sun": 12}


def test_default_day_and_past_occurrences_today():
    assert default_day(SAT, datetime(2026, 11, 28, 9, tzinfo=TZ)) == "sat"
    assert default_day(SAT, datetime(2026, 11, 29, 9, tzinfo=TZ)) == "sun"
    assert default_day(SAT, datetime(2026, 11, 24, 9, tzinfo=TZ)) == "sat"
    early = item(1, SUN, "Früh")
    early["occurrences"][0]["start"] = datetime(2026, 11, 29, 7, tzinfo=TZ).isoformat()
    late = item(2, SUN, "Spät")
    noon = datetime(2026, 11, 29, 12, tzinfo=TZ)
    assert [i["title"] for i in day_items([early, late], SUN, noon)] == ["Spät"]
    assert len(day_items([early, late], SUN, None)) == 2


def test_multi_day_offer_shows_on_both_days_with_flag(state, monkeypatch):
    raw = {
        "title": "Lüneburger Weihnachtsmarkt",
        "start": datetime(2026, 11, 24, tzinfo=TZ).isoformat(),
        "end": datetime(2026, 12, 23, tzinfo=TZ).isoformat(),
        "location": "Am Sande, 21335 Lüneburg",
        "url": "https://www.lueneburg.info/e/wm",
        "status": "scheduled",
        "date_kind": "period",
        "checked_at": datetime.now(UTC).isoformat(),
    }
    grouped = group_offers([raw], SAT)
    assert len(grouped) == 1
    days = sorted(o["start"][:10] for o in grouped[0]["occurrences"])
    assert days == [SAT.isoformat(), SUN.isoformat()]
    assert all(o["from_period"] and not o["time_confirmed"] for o in grouped[0]["occurrences"])
    grouped[0]["route"] = item(0, SAT, "x")["route"]
    publish(state, grouped)
    now = datetime(2026, 11, 27, 9, tzinfo=TZ)
    at(monkeypatch, now)
    card = state.week(SAT, "with_child", now=now)["items"][0]
    assert "Öffnungszeit prüfen" in card["flags"] and card["from_period"]
    assert card["weekend_days"] == [SAT.isoformat(), SUN.isoformat()]


def test_unclear_things_are_shown_but_ranked_lower(state, monkeypatch):
    sure = item(1, SAT, "Kinderflohmarkt Rathaus")
    estimated = item(2, SAT, "Kinderflohmarkt Schule", route="estimated")
    unknown = item(3, SAT, "Kinderflohmarkt Halle", route="unknown")
    too_far = item(4, SAT, "Kinderflohmarkt Hamburg", seconds=75 * 60)
    publish(state, [sure, estimated, unknown, too_far])
    now = datetime(2026, 11, 27, 9, tzinfo=TZ)
    at(monkeypatch, now)
    cards = state.week(SAT, "with_child", now=now)["items"]
    titles = [c["title"] for c in cards]
    assert titles == ["Kinderflohmarkt Rathaus", "Kinderflohmarkt Schule", "Kinderflohmarkt Halle"]
    assert cards[1]["flags"] == ["Fahrzeit geschätzt"] and cards[2]["flags"] == ["Fahrzeit unbekannt"]


def test_toddler_unclear_is_penalised_not_hidden_but_age_limit_still_excludes(state, monkeypatch):
    workshop = item(1, SAT, "Töpferkurs")
    adults = item(2, SAT, "Lesung ab 18 Jahren")
    publish(state, [workshop, adults])
    now = datetime(2026, 11, 27, 9, tzinfo=TZ)
    at(monkeypatch, now)
    cards = state.week(SAT, "with_child", now=now)["items"]
    assert [c["title"] for c in cards] == ["Töpferkurs"]
    assert "Kleinkind-Eignung unklar" in cards[0]["flags"]


def test_ratings_carry_over_to_similar_offers(state, monkeypatch):
    liked = item(90, SAT - timedelta(days=21), "Kinderflohmarkt Reppenstedt", location="Reppenstedt")
    disliked = item(91, SAT - timedelta(days=28), "Adventskonzert Orgel", location="St. Johannis, 21335 Lüneburg")
    for value in (liked, disliked):
        state.db.execute("INSERT INTO app_items VALUES(?,?)", (value["id"], json.dumps(value)))
    state.store.visit(liked["id"], "2026-11-07", stars=5)
    state.store.visit(disliked["id"], "2026-10-31", stars=1)
    state.db.commit()
    market = item(1, SAT, "Kinderflohmarkt Adendorf")
    concert = item(2, SAT, "Orgelkonzert im Advent", location="St. Johannis, 21335 Lüneburg")
    neutral = item(3, SAT, "Laternenumzug")
    publish(state, [concert, neutral, market])
    now = datetime(2026, 11, 27, 9, tzinfo=TZ)
    at(monkeypatch, now)
    week = state.week(SAT, "with_child", now=now)
    order = [c["title"] for c in week["items"]]
    assert order[0] == "Kinderflohmarkt Adendorf" and order[-1] == "Orgelkonzert im Advent"
    assert "Kinderflohmarkt Reppenstedt" in week["items"][0]["reason"]
    assert week["learning"]["likes"] == ["Märkte & Flohmärkte"]


def test_affinity_is_damped_and_explained():
    profile = build_profile([(item(1, SAT, "Kinderflohmarkt Bardowick"), {"visits": [{"stars": 5}]})])
    strong, reason, _ = affinity(item(2, SAT, "Kinderflohmarkt Adendorf"), profile)
    weak, _, _ = affinity(item(3, SAT, "Wochenmarkt Bleckede"), profile)
    none, empty, _ = affinity(item(4, SAT, "Orgelkonzert"), profile)
    assert 0 < weak < strong < 1 and none == 0 and empty == ""
    assert reason.startswith("Ähnlich wie „Kinderflohmarkt Bardowick“")


def fake_calendar_page(url):
    mode = re.search(r"mode:date,(\d{4}-\d{2}-\d{2}),(\d{4}-\d{2}-\d{2})", url)
    first, last = mode[1], mode[2]
    offset = int((re.search(r"/offset:(\d+)/", url) or [0, 0])[1])
    total = {first == last == "2026-11-28": 30, first == last == "2026-11-29": 5}.get(True, 35)
    rows = []
    for n in range(offset, min(total, offset + 24)):
        day = "2026-11-29" if (first == "2026-11-29" or (first != last and n >= 30)) else "2026-11-28"
        d = datetime.fromisoformat(day).strftime("%d.%m.%Y")
        rows.append(
            f'<div data-type="Event" data-globalid="e_{day}_{n}"><a class="teaser-card__link" href="https://www.lueneburg.info/event/{day}-{n}">x</a>'
            f'<span class="teaser-card__header">Termin {day} {n}</span><span class="teaser-card__subheader">{d}</span>'
            f'<div class="teaser-line__item"><i data-original="time"></i><div class="teaser-line__text">10:00</div></div>'
            f'<div class="teaser-line__item" data-name="location"><div class="teaser-line__text">Am Sande, 21335 Lüneburg</div></div></div>'
        )
    meta = json.dumps({"startdate": first, "enddate": last, "limit": 24})
    search = json.dumps({"limit": "24", "mode": f"date,{first},{last}", "offset": str(offset)})
    return (
        f"<html><body><div data-json-meta-parameters='{meta}' data-json-search-parameters='{search}' "
        f"data-overall-count='{total}'>{''.join(rows)}</div></body></html>"
    ).encode()


class Fetched:
    def __init__(self, url, body):
        self.status, self.url, self.mime, self.body = 200, url, "text/html", body
        self.sha256, self.fetched_at = hashlib.sha256(body).hexdigest(), datetime.now(UTC).isoformat()


class FakeFetcher:
    def __init__(self, single_day_supported=True):
        self.requested, self.trace, self.single = [], [], single_day_supported

    async def fetch(self, url):
        self.requested.append(url)
        if "mode:date" in url:
            body = fake_calendar_page(url)
            if not self.single and re.search(r"mode:date,([\d-]+),\1", url):
                body = body.replace(b'"enddate": "2026-11-28"', b'"enddate": "2026-11-29"')
            return Fetched(url, body)
        return Fetched(url, b"<html><body>Detail</body></html>")


def run_probe(fetcher, tmp_path):
    settings = Settings(tmp_path / "debug", max_pages=20, max_total_pages=20)
    sunday_morning = datetime(2026, 11, 29, 8, tzinfo=TZ)
    probe = Probe(settings, fetcher=fetcher, emit=lambda *a, **k: None, now=sunday_morning, weekend=SAT)
    return asyncio.run(probe.run([{"id": "lueneburg", "title": "Lüneburg", "url": LUE_ROOT}]))


def test_lueneburg_calendar_reads_saturday_and_sunday_separately(tmp_path):
    fetcher = FakeFetcher()
    report = run_probe(fetcher, tmp_path)
    modes = [m for u in fetcher.requested if (m := re.search(r"mode:([^/]+)", u))]
    assert {m[1] for m in modes} == {"date,2026-11-28,2026-11-28", "date,2026-11-29,2026-11-29"}
    days = {e["start"][:10] for e in report["events"]}
    assert days == {"2026-11-28", "2026-11-29"}
    assert len(report["events"]) == 35  # 30 Saturday rows over two pages + 5 Sunday rows
    assert report["next_weekend"] == SAT.isoformat()  # a Sunday re-check stays on the running weekend


def test_calendar_falls_back_to_weekend_filter(tmp_path):
    fetcher = FakeFetcher(single_day_supported=False)
    report = run_probe(fetcher, tmp_path)
    assert any("mode:date,2026-11-28,2026-11-29" in u for u in fetcher.requested)
    assert {e["start"][:10] for e in report["events"]} == {"2026-11-28", "2026-11-29"}
    notes = report["sources"][0]["notes"]
    assert any("Wochenendfilter" in n for n in notes)


def test_destinations_are_valid_and_seeded_once(state):
    for raw in json.loads((ROOT / "backend/destinations.json").read_text()):
        Destination.model_validate({k: v for k, v in raw.items() if not k.startswith("_")})
    first = seeds.apply(state, ROOT / "backend")
    assert first["destinations"] >= 8 and first["sources"] >= 10
    ident = state.db.execute("SELECT id FROM app_catalog").fetchone()[0]
    state.db.execute("DELETE FROM app_catalog WHERE id=?", (ident,))
    state.db.commit()
    again = seeds.apply(state, ROOT / "backend")
    assert again == {"sources": 0, "destinations": 0, "weights": False}
    assert not state.db.execute("SELECT id FROM app_catalog WHERE id=?", (ident,)).fetchone()


def test_old_default_weights_are_migrated_but_custom_ones_kept(state):
    data = state.preferences().model_dump(mode="json")
    data["weights"] = dict(seeds.OLD_DEFAULT_WEIGHTS)
    state.save_preferences(Preferences.model_validate(data))
    assert seeds.migrate_preferences(state) is True
    assert state.preferences().weights["history"] == 0.30
    data["weights"] = {"fit": 0.5, "rarity": 0.1, "recency": 0.1, "weather": 0.1, "history": 0.2}
    state.save_preferences(Preferences.model_validate(data))
    assert seeds.migrate_preferences(state) is False


def test_catalog_seasons_and_closed_days():
    wildpark = {
        "opening_seasons": [
            {"months": [3, 4, 5, 6, 7, 8, 9, 10], "opening": {"5": ["08:00-19:00"]}},
            {"months": [11, 12, 1, 2], "opening": {"5": ["09:30-16:30"]}},
        ],
        "closed_dates": ["12-26"],
    }
    assert catalog_windows(wildpark, SAT) == ["09:30-16:30"]
    assert catalog_windows(wildpark, date(2026, 6, 6)) == ["08:00-19:00"]
    assert catalog_windows(wildpark, date(2026, 12, 26)) == []


def test_destinations_reach_the_dashboard_without_router(state, monkeypatch):
    seeds.apply(state, ROOT / "backend")
    now = datetime(2026, 11, 28, 9, tzinfo=TZ)
    at(monkeypatch, now)
    monkeypatch.setattr("ff_app.engine.weekend", lambda value=None: SAT)
    state.db.execute(
        "INSERT INTO app_drafts VALUES(?,?)", (SAT.isoformat(), json.dumps({"items": [], "week": SAT.isoformat(), "input": {}, "origin_key": None}))
    )
    state.db.commit()
    asyncio.run(Engine(state, state.directory / "no-routing").route_and_publish())
    week = state.week(SAT, "with_child", now=now)
    kinds = {c["kind"] for c in week["items"]}
    assert kinds == {"destination"} and len(week["items"]) >= 5
    first = week["items"][0]
    assert first["route"]["status"] == "estimated" and first["route"]["outbound_seconds"] < 3600


def test_places_and_estimates():
    assert town_for("Am Sande, 21335 Lüneburg")["label"] == "Lüneburg"
    assert town_for("irgendwo") is None
    assert north_of_elbe(53.283, 10.933) and not north_of_elbe(53.2876, 10.734)
    route = estimate_route(Origin(), {"lat": 53.2830, "lon": 10.9330}, "now")
    assert route["elbe_crossing"] and route["status"] == "estimated"


def test_cost_label_shows_fuel_even_without_admission():
    prefs = Preferences(fuel_l_per_100km=7, fuel_eur_per_l=1.75)
    label = family_cost({}, prefs, SAT, "with_child", {"roundtrip_km": 52.0, "status": "ok"})["label"]
    assert label == "Eintritt unbekannt · Fahrt ca. 6,37 €"


def test_vehicle_choice_combustion_or_electric():
    route = {"roundtrip_km": 52.0, "status": "ok"}
    both = Preferences(
        vehicle="electric", fuel_l_per_100km=7, fuel_eur_per_l=1.75, energy_kwh_per_100km=18, electricity_eur_per_kwh=0.35
    )
    cost = family_cost({}, both, SAT, "with_child", route)
    assert cost["label"] == "Eintritt unbekannt · Fahrt E-Auto ca. 3,28 €"
    assert [(o["vehicle"], o["eur"]) for o in cost["trip_options"]] == [("combustion", 6.37), ("electric", 3.28)]
    assert cost["parts"][0]["name"] == "Strom Hin- und Rückfahrt (Elektroauto)"
    combustion = Preferences.model_validate({**both.model_dump(mode="json"), "vehicle": "combustion"})
    assert family_cost({}, combustion, SAT, "with_child", route)["label"] == "Eintritt unbekannt · Fahrt ca. 6,37 €"
    only_fuel = Preferences(vehicle="electric", fuel_l_per_100km=7, fuel_eur_per_l=1.75)
    assert family_cost({}, only_fuel, SAT, "with_child", route)["vehicle"] == "combustion"  # falls back to what is filled in
    with pytest.raises(ValueError):
        Preferences(vehicle="hydrogen")


def test_dockerfile_ships_every_data_file_the_backend_reads():
    dockerfile = (ROOT / "backend/Dockerfile").read_text()
    for name in ["sources.json", "market_sources.json", "destinations.json"]:
        assert name in dockerfile, name


def test_old_or_foreign_stored_profile_never_blocks_startup(state):
    data = state.preferences().model_dump(mode="json")
    data["fuel_type"] = "diesel"          # unknown field from another version
    data["food_eur"] = -5                 # value that no longer validates
    state.db.execute("UPDATE app_preferences SET data=? WHERE id=1", (json.dumps(data),))
    state.db.commit()
    prefs = state.preferences()
    assert prefs.interests == data["interests"] and prefs.members[2].birth_date.isoformat() == data["members"][2]["birth_date"]
    assert seeds.apply(state, ROOT / "backend")["destinations"] >= 8


def test_seeding_failure_is_logged_not_fatal(state, monkeypatch):
    monkeypatch.setattr(seeds, "seed_destinations", lambda s, root: (_ for _ in ()).throw(RuntimeError("kaputt")))
    result = seeds.apply(state, ROOT / "backend")
    assert result["destinations"] == 0 and result["sources"] >= 10
    errors = json.loads(state.db.execute("SELECT value FROM app_meta WHERE key='seed_errors'").fetchone()[0])
    assert errors == {"destinations": "RuntimeError: kaputt"}
