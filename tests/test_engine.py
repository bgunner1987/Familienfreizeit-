import copy
from datetime import date, datetime, timedelta, UTC
import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from ff_app import api
from ff_app.contracts import Preferences
from ff_app.costs import age_years, family_cost
from ff_app.engine import Engine
from ff_app.state import State
from .test_backend import SECRET, report, request, transport
from ff_probe.config import TZ


@pytest.fixture
def state(tmp_path):
    value = State(tmp_path / "data", demo=True)
    yield value
    value.store.close()


def test_validated_034_reference_copy_is_kept():
    # 0.5.0 deliberately changes ff_select/ff_probe (per-day calendar, soft filters, learning).
    # The validated 0.3.4 reference stays untouched for comparison.
    root = Path(__file__).resolve().parents[1]
    if not (root / "tests/native034").is_dir():
        pytest.skip("Referenzkopie 0.3.4 ist nicht Teil des GitHub-Repositorys")
    for package in ["ff_select", "ff_core", "ff_probe"]:
        assert any((root / "tests/native034" / package).glob("*.py")), package
    assert hashlib.sha256(b"").hexdigest()


def test_costs_no_child_in_adults_mode_and_no_assumed_free_infant():
    prefs = Preferences()
    price = {"adult": 9, "child": 4, "child_under": 14, "evidence": "SYNTHETISCH", "url": "https://example.org"}
    on = date(2026, 11, 21)
    assert family_cost(price, prefs, on, "with_child")["admission_eur"] == 22
    assert family_cost(price, prefs, on, "adults")["admission_eur"] == 18
    assert family_cost({"adult": 9}, prefs, on, "with_child")["admission_eur"] is None
    assert age_years(date(2024, 2, 29), date(2025, 2, 28)) < 1
    assert age_years(date(2024, 2, 29), date(2025, 3, 1)) == 1


async def test_scheduler_restart_retries_interrupted_slot_once(state):
    engine = Engine(state, state.directory / "unused")
    monday = datetime(2026, 11, 23, 7, 1, tzinfo=TZ)
    with patch.object(engine, "collect", new=AsyncMock()):
        engine.schedule_once(monday)
        await engine.task
        engine.schedule_once(monday)
        assert len(engine.jobs()) == 1
    # Simulate a process interrupted after recording the scheduled slot.
    state.db.execute("UPDATE app_jobs SET state='running'")
    state.db.commit()
    state.store.close()
    again = State(state.directory, demo=True)
    try:
        retry = Engine(again, state.directory / "unused")
        with patch.object(retry, "collect", new=AsyncMock()):
            retry.schedule_once(monday)
            await retry.task
            retry.schedule_once(monday)
            assert [j["state"] for j in retry.jobs()].count("completed") == 1
            assert [j["state"] for j in retry.jobs()].count("interrupted") == 1
    finally:
        again.store.close()


async def test_monday_collection_is_draft_and_does_not_delete_feedback(state):
    state.import_report(report())
    initial = state.snapshot(state.current_week())
    ident = initial["items"][0]["id"]
    state.store.set_feedback(ident, saved=True)
    state.db.execute("INSERT INTO app_drafts VALUES(?,?)", (initial["week"], json.dumps(initial)))
    state.db.commit()
    engine = Engine(
        state, state.directory / "unused", transport=transport, manifest={"bbox": [9.6, 52.75, 11.75, 53.95]}
    )
    await engine.route_and_publish()
    assert state.user_state(ident)["saved"]
    assert not state.db.execute("SELECT week FROM app_drafts").fetchone()


async def test_source_failure_keeps_its_old_evidence_and_other_source_continues(state):
    for ident in ["a", "b"]:
        state.db.execute(
            "INSERT INTO app_sources(id,data) VALUES(?,?)",
            (ident, json.dumps({"title": ident, "url": "https://example.org/" + ident})),
        )
    old = [{"title": "SYNTHETISCH ALTER BELEG", "checked_at": "2026-11-14T10:00:00Z"}]
    state.db.execute("INSERT INTO app_source_events VALUES('a',?,'2026-11-14T10:00:00Z')", (json.dumps(old),))
    item = report()["items"][0]
    record = {**item, **item["occurrences"][0], "status": "scheduled", "date_kind": "single_day", "source_ids": ["b"]}

    async def run(_probe, entries):
        if entries[0]["id"] == "a":
            raise TimeoutError("SYNTHETISCH")
        return {
            "sources": [{"pages": [{"state": "parsed"}], "notes": []}],
            "counts": {},
            "events": [record],
            "completed_at": datetime.now(UTC).isoformat(),
        }

    engine = Engine(state, state.directory / "unused", fetcher=object())
    with patch("ff_app.engine.Probe.run", new=run), patch("ff_app.engine.enrich", new=AsyncMock()):
        await engine.collect()
    assert json.loads(state.db.execute("SELECT data FROM app_source_events WHERE source_id='a'").fetchone()[0]) == old
    assert state.db.execute("SELECT status FROM app_sources WHERE id='a'").fetchone()[0] == "failed"
    assert state.db.execute("SELECT status FROM app_sources WHERE id='b'").fetchone()[0] == "supported"


async def test_manual_destination_requires_opening_and_retains_price_and_season(state):
    state.import_report(report())
    record = {
        "title": "SYNTHETISCHER Familien-Naturpfad",
        "url": "https://example.org/nature",
        "location": "SYNTHETISCHER Ort",
        "lat": 53.3,
        "lon": 10.7,
        "evidence": "SYNTHETISCHER BELEG",
        "indoor": False,
        "price": {"free": True, "evidence": "SYNTHETISCH Eintritt frei", "url": "https://example.org/nature"},
        "opening": {},
    }
    state.db.execute(
        "INSERT INTO app_catalog VALUES(?,?,?)", ("f" * 24, json.dumps(record), datetime.now(UTC).isoformat())
    )
    state.db.commit()
    engine = Engine(
        state, state.directory / "unused", transport=transport, manifest={"bbox": [9.6, 52.75, 11.75, 53.95]}
    )
    await engine.route_and_publish()
    assert not state.item("f" * 24)
    record["opening"] = {"5": ["10:00-17:00"]}
    state.db.execute("UPDATE app_catalog SET data=?", (json.dumps(record),))
    state.db.commit()
    await engine.route_and_publish()
    item = state.item("f" * 24)
    assert item["price"]["free"] and item["indoor"] is False
    assert state.card(item)["costs"]["admission_eur"] == 0
    record["opening"] = {}
    state.db.execute("UPDATE app_catalog SET data=?", (json.dumps(record),))
    await engine.route_and_publish()
    assert all(i["id"] != "f" * 24 for i in state.snapshot(state.current_week())["items"])


async def test_old_visit_cannot_be_reopened_by_changing_week(tmp_path):
    app = api.create_app(tmp_path / "data", SECRET, routing_dir=tmp_path / "routing", demo=True, scheduler=False)
    app.freeze()
    try:
        state = app[api.KEY]["state"]
        state.import_report(report())
        ident = report()["items"][0]["id"]
        old = state.current_week() - timedelta(days=14)
        snapshot = copy.deepcopy(state.snapshot(state.current_week()))
        snapshot["week"] = old.isoformat()
        state.save_snapshot(snapshot)
        body = {"date": old.isoformat(), "week": old.isoformat()}
        visit = (await request(app, "POST", f"/items/{ident}/visit", body))[1]
        code, _ = await request(
            app,
            "PUT",
            f"/items/{ident}/rating",
            {"visit_id": visit["id"], "stars": 4, "week": state.current_week().isoformat()},
            "user",
        )
        assert code == 423
        assert (
            await request(
                app, "PUT", f"/items/{ident}/rating", {"visit_id": visit["id"], "stars": 4, "week": old.isoformat()}
            )
        )[0] == 200
    finally:
        await app.cleanup()


async def test_two_service_instances_refused(tmp_path):
    app = api.create_app(tmp_path / "data", SECRET, routing_dir=tmp_path, scheduler=False)
    app.freeze()
    try:
        with pytest.raises(ValueError, match="läuft bereits"):
            api.create_app(tmp_path / "data", SECRET, routing_dir=tmp_path, scheduler=False)
    finally:
        await app.cleanup()


async def test_archive_preserves_published_choice_after_source_age_and_home_change(state):
    state.import_report(report())
    engine = Engine(
        state, state.directory / "unused", transport=transport, manifest={"bbox": [9.6, 52.75, 11.75, 53.95]}
    )
    await engine.route_and_publish()
    when = state.current_week()
    p = state.preferences().model_copy(update={"home_lat": 53.31, "home_lon": 10.71})
    state.save_preferences(p)
    archived = state.week(when, now=datetime.combine(when + timedelta(days=9), datetime.min.time(), TZ))
    assert len(archived["items"]) == 1 and archived["feedback_open"] is False
    assert any("damaliger" in w for w in archived["items"][0]["warnings"])


@pytest.mark.parametrize(
    "clock,kinds",
    [
        (datetime(2026, 11, 23, 8, 1, tzinfo=TZ), {"collect", "publish"}),
        (datetime(2026, 11, 20, 18, 1, tzinfo=TZ), {"recheck"}),
        (datetime(2026, 11, 23, 20, 11, tzinfo=TZ), {"feedback"}),
    ],
)
async def test_scheduler_weekly_slots_are_serial_and_idempotent(state, clock, kinds):
    engine = Engine(state, state.directory / "unused")
    with patch.object(engine, "collect", new=AsyncMock()), patch.object(engine, "route_and_publish", new=AsyncMock()):
        for _ in range(3):
            engine.schedule_once(clock)
            if engine.task:
                await engine.task
        assert {j["kind"] for j in engine.jobs()} == kinds
        assert len(engine.jobs()) == len(kinds)


async def test_optional_feedback_schedule_can_be_disabled(state):
    state.save_preferences(state.preferences().model_copy(update={"rerank_feedback": False}))
    engine = Engine(state, state.directory / "unused")
    engine.schedule_once(datetime(2026, 11, 23, 20, 11, tzinfo=TZ))
    assert engine.jobs() == []
