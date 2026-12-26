"""A config entry and a backend that answers like version 0.5.3."""

import json
import re
from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.familienfreizeit.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

URL = "http://192.168.1.20:8766"
SECRET = "synthetic-secret-for-tests-only-0123456789"
INSTANCE = "synthetic-instance"
OPTIONS = {"home_zone": "zone.home", "mode": "with_child"}


class Backend:
    """Answer by method and path, and remember what was asked."""

    def __init__(self) -> None:
        """Start with the answers of an idle backend."""
        self.error: Exception | None = None
        self.secrets = {SECRET}
        self.calls: list[tuple[str, str, dict[str, str], Any, str]] = []
        self.answers: dict[tuple[str, str], tuple[int, Any]] = {
            ("GET", "/health"): (
                200,
                {
                    "status": "ok",
                    "version": "0.5.3",
                    "api_version": 1,
                    "instance_id": INSTANCE,
                },
            ),
            ("GET", "/status"): (
                200,
                {
                    "version": "0.5.3",
                    "ai": "Regelbasiert; Jetson nicht verbunden",
                    "jobs": [{"id": "1", "state": "completed"}],
                    "source_errors": 2,
                    "vehicle": "combustion",
                    "last_publication": "2026-12-21T07:00:05+00:00",
                },
            ),
            ("GET", "/current-week"): (200, {"items": [{"id": "a"}, {"id": "b"}]}),
            ("GET", "/preferences"): (
                200,
                {"vehicle": "combustion", "interests": "SYNTHETIC"},
            ),
            ("GET", "/diagnostics"): (200, {"version": "0.5.3", "schema": 1}),
            ("PUT", "/context"): (200, {"status": "ok"}),
            ("PUT", "/preferences"): (200, {}),
            ("POST", "/refresh"): (202, {"id": "2", "state": "running"}),
        }

    def data(self, method: str, path: str) -> dict[str, Any]:
        """Return the answer, to change it."""
        return self.answers[method, path][1]

    def called(self, method: str, path: str) -> list[Any]:
        """Return the bodies of all requests to this path."""
        return [call[3] for call in self.calls if call[:2] == (method, path)]

    async def handle(self, method: str, url: Any, data: Any) -> Any:
        """Answer one request."""
        path = url.path.removeprefix("/api/v1")
        self.calls.append((method.upper(), path, dict(url.query), data, str(url)))
        if self.error:
            raise self.error
        status, body = self.answers.get(
            (method.upper(), path), (404, {"message": "Angebot nicht gefunden"})
        )
        return AiohttpClientMockResponse(
            method,
            url,
            status=status,
            response=body if isinstance(body, bytes) else json.dumps(body).encode(),
        )


@pytest.fixture
def backend(aioclient_mock: AiohttpClientMocker) -> Backend:
    """Replace the network."""
    fake = Backend()

    async def handle(method: str, url: Any, data: Any) -> Any:
        token = aioclient_mock.mock_calls[-1][3]["Authorization"]
        if token.removeprefix("Bearer ") not in fake.secrets and not fake.error:
            return AiohttpClientMockResponse(
                method,
                url,
                status=401,
                json={"message": "Authentifizierung erforderlich"},
            )
        return await fake.handle(method, url, data)

    for method in ("get", "post", "put", "delete"):
        aioclient_mock.request(method, re.compile(r"/api/v1/"), side_effect=handle)
    return fake


@pytest.fixture(autouse=True)
async def zone(hass: HomeAssistant) -> None:
    """Home Assistant always sets up the zones, and this integration after them."""
    assert await async_setup_component(hass, "zone", {})


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return an entry as the config flow creates it."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Familienfreizeit",
        unique_id=INSTANCE,
        minor_version=2,
        data={"backend_url": URL, "service_secret": SECRET},
        options=OPTIONS,
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def loaded(
    hass: HomeAssistant, entry: MockConfigEntry, backend: Backend
) -> MockConfigEntry:
    """Return the entry after a successful setup."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
