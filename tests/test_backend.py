"""Actual API/middlewares with aiohttp mock requests; no TCP or real device claim."""

import asyncio
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, UTC
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import make_mocked_request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from ff_app import api
from ff_app.state import State, feedback_open, weekend
from ff_select.grouping import group_offers
from ff_probe.config import TZ

SECRET = "SYNTHETIC_FIXTURE_SECRET_" + "x" * 40


def report():
    when = weekend()
    event = {
        "id": "fixture",
        "title": "SYNTHETISCHE Familienausstellung",
        "location": "SYNTHETISCHES Museum, Teststraße 1, 21335 Lüneburg",
        "url": "https://example.org/synthetic",
        "start": when.isoformat() + "T10:00:00+01:00",
        "end": None,
        "time_confirmed": True,
        "status": "scheduled",
        "date_kind": "single_day",
        "evidence": "SYNTHETISCHER TESTBELEG",
        "method": "synthetic_fixture",
        "checked_at": datetime.now(UTC).isoformat(),
        "source_ids": ["fixture"],
        "lat": 53.3,
        "lon": 10.7,
    }
    return {
        "mode": "OFFLINE_REPLAY",
        "weekend": when.isoformat(),
        "items": group_offers([event], when),
        "input": {"accepted": 1},
    }


async def transport(path):
    return {
        "code": "Ok",
        "waypoints": [{"distance": 0}, {"distance": 0}],
        "routes": [
            {
                "duration": 1800,
                "distance": 10000,
                "legs": [{"steps": [{"mode": "driving"}]}],
                "geometry": {"type": "LineString", "coordinates": [[10.73, 53.29], [10.7, 53.3]]},
            }
        ],
    }


async def request(app, method, path, body=None, role="admin", headers=None):
    token = SECRET if role == "admin" else api.feedback_token(SECRET) if role == "user" else "invalid"
    req = make_mocked_request(
        method,
        "/api/v1" + path,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token, **(headers or {})},
        app=app,
    )
    req._read_bytes = json.dumps(body or {}).encode()
    match = await app.router.resolve(req)
    match.add_app(app)
    req._match_info = match
    result = await api.errors(req, lambda r: api.auth(r, match.handler))
    return result.status, json.loads(result.text)


class BackendTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name) / "data"
        self.app = api.create_app(
            self.directory,
            SECRET,
            routing_dir=Path(self.temp.name) / "routing",
            demo=True,
            scheduler=False,
            transport=transport,
            manifest={"bbox": [9.6, 52.75, 11.75, 53.95], "map_timestamp": "SYNTHETIC"},
        )
        self.app.freeze()
        self.state = self.app[api.KEY]["state"]
        # 0.5.0 seeds researched destinations; these API tests use exactly one synthetic offer.
        self.state.db.execute("DELETE FROM app_catalog")
        self.state.db.commit()
        self.state.import_report(report())
        await self.app[api.KEY]["engine"].route_and_publish()
        self.ident = self.state.snapshot(self.state.current_week())["items"][0]["id"]
        self.week = self.state.current_week().isoformat()

    async def asyncTearDown(self):
        await self.app.cleanup()
        self.temp.cleanup()

    async def test_health_auth_and_api_contract(self):
        self.assertEqual((await request(self.app, "GET", "/health", role="invalid"))[0], 401)
        code, data = await request(self.app, "GET", "/health")
        self.assertEqual(code, 200)
        self.assertEqual(data["api_version"], 1)
        self.assertEqual(data["version"], "0.5.2")
        self.assertNotIn(SECRET, str(data))

    async def test_three_modes_keep_data_and_have_model_routes(self):
        for mode in ["with_child", "adults", "flexible"]:
            code, data = await request(self.app, "GET", "/current-week?day=sat&mode=" + mode, role="user")
            self.assertEqual(code, 200)
            self.assertEqual(len(data["items"]), 1)
            self.assertEqual(data["items"][0]["route"]["outbound_minutes"], 30)
            self.assertIn("unbekannt", data["items"][0]["costs"]["label"].lower())

    async def test_bookmark_interest_visit_stars_note_change_remove(self):
        base = "/items/" + self.ident
        self.assertEqual((await request(self.app, "PUT", base + "/bookmark", {"saved": True}, "user"))[0], 200)
        self.assertEqual(
            (
                await request(
                    self.app, "PUT", base + "/feedback", {"kind": "interest", "value": 1, "week": self.week}, "user"
                )
            )[0],
            200,
        )
        code, visit = await request(
            self.app,
            "POST",
            base + "/visit",
            {"date": datetime.now(TZ).date().isoformat(), "note": "SYNTHETISCHE NOTIZ", "week": self.week},
            "user",
        )
        self.assertEqual(code, 201)
        for stars in [4, 5, None]:
            self.assertEqual(
                (
                    await request(
                        self.app,
                        "PUT",
                        base + "/rating",
                        {"visit_id": visit["id"], "stars": stars, "week": self.week},
                        "user",
                    )
                )[0],
                200,
            )
        self.assertEqual(
            (
                await request(
                    self.app, "PUT", base + "/rating", {"visit_id": visit["id"], "stars": 4, "week": self.week}, "user"
                )
            )[0],
            200,
        )
        data = (await request(self.app, "GET", "/item-details/" + self.ident, role="user"))[1]
        self.assertTrue(data["user"]["saved"])
        self.assertEqual(data["user"]["visits"][0]["stars"], 4)
        self.assertEqual(data["user"]["visits"][0]["note"], "SYNTHETISCHE NOTIZ")

    async def test_duplicate_visit_calls_do_not_duplicate_rows(self):
        payload = {"date": datetime.now(TZ).date().isoformat(), "week": self.week}
        a, b = await asyncio.gather(
            request(self.app, "POST", f"/items/{self.ident}/visit", payload, "user"),
            request(self.app, "POST", f"/items/{self.ident}/visit", payload, "user"),
        )
        self.assertEqual(a[1]["id"], b[1]["id"])
        self.assertEqual(self.state.db.execute("SELECT COUNT(*) FROM visits").fetchone()[0], 1)

    async def test_profile_is_admin_only_and_does_not_infer_interests(self):
        self.assertEqual((await request(self.app, "GET", "/preferences", role="user"))[0], 403)
        p = (await request(self.app, "GET", "/preferences"))[1]
        self.assertEqual(p["interests"], "")
        p["interests"] = "SYNTHETISCH Natur"
        self.assertEqual((await request(self.app, "PUT", "/preferences", p))[0], 200)
        self.assertEqual(self.state.preferences().interests, "SYNTHETISCH Natur")

    async def test_invalid_ratings_and_future_visit_rejected(self):
        self.assertEqual(
            (
                await request(
                    self.app,
                    "PUT",
                    f"/items/{self.ident}/rating",
                    {"visit_id": "none", "stars": 6, "week": self.week},
                    "user",
                )
            )[0],
            422,
        )
        future = (datetime.now(TZ).date() + timedelta(days=1)).isoformat()
        self.assertEqual(
            (
                await request(
                    self.app, "POST", f"/items/{self.ident}/visit", {"date": future, "week": self.week}, "user"
                )
            )[0],
            422,
        )

    async def test_admin_sources_regular_user_cannot_mutate(self):
        self.assertEqual((await request(self.app, "GET", "/sources", role="user"))[0], 403)
        self.assertEqual(
            (
                await request(
                    self.app, "POST", "/sources", {"title": "SYNTHETISCH", "url": "https://example.org"}, "user"
                )
            )[0],
            403,
        )
        with patch("ff_app.api.validate_url", new=AsyncMock()):
            code, data = await request(
                self.app, "POST", "/sources", {"title": "SYNTHETISCH", "url": "https://example.org"}
            )
        self.assertEqual(code, 201)
        self.assertEqual((await request(self.app, "DELETE", "/sources/" + data["id"]))[0], 200)

    async def test_private_source_is_refused_by_security_validator(self):
        for url in ["http://127.0.0.1/", "http://169.254.169.254/latest/meta-data/", "file:///etc/passwd"]:
            code, _ = await request(self.app, "POST", "/sources", {"title": "SYNTHETISCH", "url": url})
            self.assertEqual(code, 422)

    async def test_refresh_lock_and_idempotency(self):
        engine = self.app[api.KEY]["engine"]

        async def wait(_ident=None):
            await asyncio.sleep(1)

        with patch.object(engine, "route_and_publish", new=wait):
            first = await request(
                self.app, "POST", "/refresh", {"kind": "feedback"}, headers={"X-Idempotency-Key": "synthetic-key-01"}
            )
            second = await request(
                self.app, "POST", "/refresh", {"kind": "feedback"}, headers={"X-Idempotency-Key": "synthetic-key-01"}
            )
            third = await request(self.app, "POST", "/refresh", {"kind": "feedback"})
            self.assertEqual(first[0], 202)
            self.assertEqual(second[1]["id"], first[1]["id"])
            self.assertEqual(third[0], 409)

    async def test_home_change_invalidates_previous_origin_until_reroute(self):
        self.assertEqual(len(self.state.week(self.state.current_week(), day="sat")["items"]), 1)
        engine = self.app[api.KEY]["engine"]
        with patch.object(engine, "request_rerank"):
            code, _ = await request(self.app, "PUT", "/context", {"home_lat": 53.31, "home_lon": 10.71})
        self.assertEqual(code, 200)
        # 0.5.0: offers stay visible while re-routing, with an explicit hint instead of an empty page.
        stale = self.state.week(self.state.current_week(), day="sat")
        self.assertIn("vorherigen Startpunkt", stale["diagnostics"]["message"])
        await engine.route_and_publish()
        self.assertEqual(len(self.state.week(self.state.current_week(), day="sat")["items"]), 1)

    async def test_diagnostics_does_not_leak_secrets_birthdays_or_home(self):
        data = (await request(self.app, "GET", "/diagnostics"))[1]
        self.assertNotIn(SECRET, str(data))
        self.assertNotIn("2024-01-01", str(data))
        self.assertNotIn("53.293", str(data))

    async def test_history_remains_after_item_disappears_from_current_snapshot(self):
        await request(self.app, "PUT", f"/items/{self.ident}/bookmark", {"saved": True}, "user")
        self.state.save_snapshot({"week": self.week, "items": [], "input": {}, "origin_key": None})
        history = (await request(self.app, "GET", "/history", role="user"))[1]
        self.assertEqual(history["items"][0]["id"], self.ident)

    async def test_demo_directory_rejected_for_production(self):
        with self.assertRaisesRegex(ValueError, "Demo"):
            State(self.directory, demo=False)

    async def test_archive_cutoff_monday_twenty_berlin(self):
        saturday = datetime(2026, 10, 24, tzinfo=TZ).date()
        self.assertTrue(feedback_open(saturday, datetime(2026, 10, 26, 19, 59, tzinfo=TZ)))
        self.assertFalse(feedback_open(saturday, datetime(2026, 10, 26, 20, 0, tzinfo=TZ)))

    async def test_persistence_reopen_with_saved_four_star_visit(self):
        body = {"date": datetime.now(TZ).date().isoformat(), "week": self.week}
        vid = (await request(self.app, "POST", f"/items/{self.ident}/visit", body, "user"))[1]["id"]
        await request(
            self.app, "PUT", f"/items/{self.ident}/rating", {"visit_id": vid, "stars": 4, "week": self.week}, "user"
        )
        await self.app.cleanup()
        self.app = api.create_app(
            self.directory,
            SECRET,
            routing_dir=Path(self.temp.name) / "routing",
            demo=True,
            scheduler=False,
            transport=transport,
            manifest={},
        )
        self.app.freeze()
        reopened = (await request(self.app, "GET", "/item-details/" + self.ident, role="user"))[1]
        self.assertEqual(reopened["user"]["visits"][0]["stars"], 4)


if __name__ == "__main__":
    unittest.main()
