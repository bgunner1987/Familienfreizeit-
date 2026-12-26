"""The bridge between the card and the backend, with the rights of the user."""

import hashlib
import hmac
from typing import Any

import aiohttp
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant.typing import WebSocketGenerator

from custom_components.familienfreizeit.const import DOMAIN
from homeassistant.core import HomeAssistant

from .conftest import OPTIONS, SECRET, Backend

ITEM = "/items/" + "a" * 32
FEEDBACK_TOKEN = hmac.new(
    SECRET.encode(), b"familienfreizeit-feedback-v1", hashlib.sha256
).hexdigest()


@pytest.fixture
def ask(hass: HomeAssistant, hass_ws_client: WebSocketGenerator) -> Any:
    """Return a function that sends one request as the card does."""

    async def send(token: str | None = None, **message: Any) -> dict[str, Any]:
        client = await hass_ws_client(hass, *([token] if token else []))
        await client.send_json_auto_id({"type": "familienfreizeit/request", **message})
        return await client.receive_json()

    return send


def tokens(mock: AiohttpClientMocker) -> set[str]:
    """Return the tokens of all requests so far."""
    return {call[3]["Authorization"].removeprefix("Bearer ") for call in mock.mock_calls}


async def test_read(loaded: MockConfigEntry, backend: Backend, ask: Any) -> None:
    """The card gets the answer of the backend, with or without the entry ID."""
    for extra in ({}, {"entry_id": loaded.entry_id}):
        answer = await ask(
            method="GET", path="/current-week", query={"mode": "adults"}, **extra
        )
        assert answer["result"] == {"items": [{"id": "a"}, {"id": "b"}]}
        assert backend.calls[-1][2] == {"mode": "adults"}


async def test_write_refreshes_entities(
    hass: HomeAssistant, loaded: MockConfigEntry, backend: Backend, ask: Any
) -> None:
    """A change by an administrator reaches the entities at once."""
    backend.data("GET", "/status")["vehicle"] = "electric"
    answer = await ask(method="PUT", path="/preferences", body={"vehicle": "electric"})
    assert answer["success"]
    await hass.async_block_till_done()
    assert backend.called("PUT", "/preferences") == [{"vehicle": "electric"}]
    assert hass.states.get("select.familienfreizeit_vehicle").state == "Elektroauto"


async def test_admin_reads_one_source(
    loaded: MockConfigEntry, backend: Backend, ask: Any
) -> None:
    """The source editor opens a single source."""
    path = "/sources/" + "b" * 32
    backend.answers["GET", path] = (200, {"name": "SYNTHETIC"})
    answer = await ask(method="GET", path=path)
    assert answer["result"] == {"name": "SYNTHETIC"}


async def test_user_without_admin_rights(
    loaded: MockConfigEntry,
    backend: Backend,
    ask: Any,
    hass_read_only_access_token: str,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Other users can rate, but only with the token the backend limits itself."""
    backend.secrets.add(FEEDBACK_TOKEN)
    backend.answers["PUT", f"{ITEM}/rating"] = (200, {"stars": 4})
    aioclient_mock.mock_calls.clear()
    answer = await ask(
        hass_read_only_access_token,
        method="PUT",
        path=f"{ITEM}/rating",
        body={"stars": 4},
    )
    assert answer["result"] == {"stars": 4}
    assert aioclient_mock.mock_calls[0][3]["Authorization"] == f"Bearer {FEEDBACK_TOKEN}"

    before = len(backend.calls)
    for method, path in (
        ("GET", "/preferences"),
        ("GET", "/sources"),
        ("PUT", "/preferences"),
        ("POST", "/refresh"),
        ("DELETE", f"{ITEM}/visit"),
    ):
        answer = await ask(hass_read_only_access_token, method=method, path=path)
        assert answer["error"]["code"] == "unauthorized", path
    assert len(backend.calls) == before


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ({"method": "PATCH", "path": "/status"}, "invalid_format"),
        ({"method": "GET"}, "invalid_format"),
        ({"method": "GET", "path": "/status", "query": {"day": {}}}, "invalid_format"),
        ({"method": "GET", "path": "/status", "query": {"x": "1"}}, "invalid_query"),
        ({"method": "GET", "path": "/../../secrets"}, "unauthorized"),
        ({"method": "GET", "path": "/status?x=1"}, "unauthorized"),
        ({"method": "GET", "path": "/status", "entry_id": "unknown"}, "unavailable"),
    ],
)
async def test_invalid_input(
    loaded: MockConfigEntry,
    backend: Backend,
    ask: Any,
    message: dict[str, Any],
    code: str,
) -> None:
    """Nothing unexpected reaches the backend."""
    before = len(backend.calls)
    answer = await ask(**message)
    assert answer["error"]["code"] == code
    assert len(backend.calls) == before


async def test_backend_error(
    loaded: MockConfigEntry, backend: Backend, ask: Any
) -> None:
    """The card can show the message of the backend."""
    answer = await ask(method="GET", path="/item-details/" + "a" * 32)
    assert answer["error"] == {
        "code": "backend_error",
        "message": "Angebot nicht gefunden",
    }
    backend.error = aiohttp.ClientConnectionError("SYNTHETIC")
    answer = await ask(method="GET", path="/status")
    assert "nicht erreichbar" in answer["error"]["message"]


async def test_offline_at_start(
    hass: HomeAssistant, entry: MockConfigEntry, backend: Backend, ask: Any
) -> None:
    """The card explains why there is no data yet."""
    backend.error = TimeoutError()
    await hass.config_entries.async_setup(entry.entry_id)
    answer = await ask(method="GET", path="/status")
    assert answer["error"]["code"] == "unavailable"
    assert "Pi-Backend" in answer["error"]["message"]


async def test_two_backends_need_entry_id(
    hass: HomeAssistant, loaded: MockConfigEntry, backend: Backend, ask: Any
) -> None:
    """The card has to say which backend it means."""
    second = MockConfigEntry(
        domain=DOMAIN,
        unique_id="second",
        minor_version=2,
        data=loaded.data,
        options=OPTIONS,
    )
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    answer = await ask(method="GET", path="/status")
    assert answer["error"]["code"] == "entry_required"
    answer = await ask(method="GET", path="/status", entry_id=second.entry_id)
    assert answer["success"]
