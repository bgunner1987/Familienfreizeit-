"""Loopback-only DOM E2E harness. Never install as a production service."""

import asyncio
import importlib
import json
import secrets
import sys
from datetime import datetime, UTC
from pathlib import Path
from unittest.mock import AsyncMock, patch

import aiohttp
from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))
from tests.ha_harness import load_bridge, Connection, Coordinator, Hass
from tests.test_backend import transport
from ff_app.api import create_app, KEY
from ff_app.state import weekend
from ff_core.parsers import parse_html
from ff_select.grouping import group_offers


async def main(directory):
    app = create_app(
        directory,
        secrets.token_urlsafe(48),
        routing_dir=directory / "unused-routing",
        demo=True,
        scheduler=False,
        transport=transport,
        manifest={"bbox": [9.6, 52.75, 11.75, 53.95], "map_timestamp": "SYNTHETIC"},
    )
    state = app[KEY]["state"]
    if not state.db.execute("SELECT week FROM app_snapshots").fetchone():
        raw = (ROOT / "fixtures/demo_events.html").read_text().replace("__SATURDAY__", weekend().isoformat())
        events = parse_html(raw.encode(), "https://example.org/synthetic-events").events
        records = []
        for event in events:
            value = event.model_dump(mode="json")
            value.update(checked_at=datetime.now(UTC).isoformat(), source_ids=["synthetic"], date_kind="single_day")
            records.append(value)
        state.import_report(
            {"mode": "OFFLINE_REPLAY", "weekend": weekend().isoformat(), "items": group_offers(records, weekend())}
        )
        await app[KEY]["engine"].route_and_publish()
    bridge = load_bridge()
    Client = importlib.import_module("custom_components.familienfreizeit.client").Client
    session = aiohttp.ClientSession()
    holder = {}

    async def ha(request):
        msg = await request.json()
        msg.update(id=1, entry_id="harness-entry")
        conn = Connection(request.headers.get("X-Synthetic-Role") != "user")
        with patch("ff_app.api.validate_url", new=AsyncMock()):
            await bridge.ws_request(holder["hass"], conn, msg)
        return web.json_response({"error": conn.error} if conn.error else {"result": conn.result})

    app.router.add_post("/synthetic-ha-bridge", ha)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    holder["hass"] = Hass(Coordinator(Client(session, f"http://127.0.0.1:{port}", app[KEY]["secret"])))
    print(json.dumps({"url": f"http://127.0.0.1:{port}", "mode": "SYNTHETIC_DOM_HARNESS"}), flush=True)
    try:
        while True:
            line = await asyncio.to_thread(sys.stdin.readline)
            if not line:
                break
            value = json.loads(line)
            async with session.post(
                f"http://127.0.0.1:{port}/synthetic-ha-bridge",
                json=value["msg"],
                headers={
                    "X-Synthetic-Role": value.get("role", "admin"),
                    "Authorization": "Bearer " + app[KEY]["secret"],
                },
            ) as response:
                answer = await response.json()
            print(json.dumps({"rpc": value["rpc"], **answer}), flush=True)
    finally:
        await session.close()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
