import importlib
import json
from datetime import datetime, timedelta, UTC

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from ff_app.contracts import Preferences
from ff_app.weather import adjust
from .ha_harness import load_bridge


async def test_ha_client_reads_complete_chunked_json_and_refuses_redirect_and_oversize():
    load_bridge()
    client_module = importlib.import_module("custom_components.familienfreizeit.client")
    expected = {"title": "SYNTHETISCH", "items": ["data"] * 1000}

    async def chunked(request):
        response = web.StreamResponse(headers={"Content-Type": "application/json"})
        await response.prepare(request)
        body = json.dumps(expected).encode()
        await response.write(body[:9])
        await response.write(body[9:])
        await response.write_eof()
        return response

    async def huge(request):
        return web.json_response({"data": "x" * 2_000_001})

    async def redirect(request):
        raise web.HTTPFound("https://example.org")

    app = web.Application()
    app.router.add_get("/api/v1/chunked", chunked)
    app.router.add_get("/api/v1/huge", huge)
    app.router.add_get("/api/v1/redirect", redirect)
    async with TestServer(app) as server, ClientSession() as session:
        client = client_module.Client(session, str(server.make_url("")).rstrip("/"), "SYNTHETIC" * 5)
        assert await client.request("GET", "/chunked") == expected
        with pytest.raises(client_module.BackendError, match="groß"):
            await client.request("GET", "/huge")
        with pytest.raises(client_module.BackendError):
            await client.request("GET", "/redirect")


def test_weather_unknown_is_neutral_and_verified_outdoor_rain_has_transparent_penalty():
    now = datetime.now(UTC)
    p = Preferences(weather=[{"datetime": now.isoformat(), "condition": "rainy"}], weather_updated=now)

    def row():
        return {
            "uncertainty": ["Wetter nicht berücksichtigt"],
            "usable_starts": [now.isoformat()],
            "score_components": {"season_weather": 0.5},
            "selection_score": 50,
        }

    unknown, outdoor, stale = row(), row(), row()
    adjust(unknown, {}, p, now)
    adjust(outdoor, {"indoor": False}, p, now)
    adjust(stale, {"indoor": False}, p, now + timedelta(days=3))
    assert unknown["selection_score"] == 50 and stale["selection_score"] == 50
    assert outdoor["selection_score"] < 50 and "Outdoor" in outdoor["uncertainty"][-1]
