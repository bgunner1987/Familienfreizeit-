"""Polling, the context for the backend, errors and the repair issue."""

from datetime import timedelta
import logging
from typing import Any

import aiohttp
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.familienfreizeit.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, issue_registry as ir

from .conftest import OPTIONS, SECRET, Backend

STATUS = "sensor.familienfreizeit_status"
FORECAST = {
    "datetime": "2026-12-26",
    "condition": "rainy",
    "temperature": 4.0,
    "templow": 1.0,
    "precipitation_probability": 80,
    "wind_speed": 12,
}


async def poll(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, minutes: int = 2
) -> None:
    """Let the next update happen."""
    freezer.tick(timedelta(minutes=minutes, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def mock_forecast(hass: HomeAssistant, result: Any) -> list[dict[str, Any]]:
    """Replace the weather action."""
    calls = []

    async def forecasts(call: Any) -> Any:
        calls.append(dict(call.data))
        if isinstance(result, Exception):
            raise result
        return result

    hass.services.async_register(
        "weather",
        "get_forecasts",
        forecasts,
        supports_response=SupportsResponse.ONLY,
    )
    return calls


@pytest.fixture
def with_weather(hass: HomeAssistant, entry: MockConfigEntry) -> MockConfigEntry:
    """Return an entry with a weather entity."""
    hass.config_entries.async_update_entry(
        entry, options={**OPTIONS, "weather_entity": "weather.home"}
    )
    return entry


async def test_polls_every_two_minutes(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    backend: Backend,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The status follows the backend; the home zone is only sent every 6 hours."""
    assert hass.states.get(STATUS).state == "bereit"
    assert backend.called("PUT", "/context") == [
        {
            "home_lat": hass.config.latitude,
            "home_lon": hass.config.longitude,
            "home_label": "HA-Heimzone (lokal)",
            "weather": [],
            "weather_source": "",
        }
    ]
    backend.data("GET", "/status")["jobs"] = [{"id": "1", "state": "running"}]
    await poll(hass, freezer)
    assert hass.states.get(STATUS).state == "läuft"
    assert len(backend.called("PUT", "/context")) == 1
    await poll(hass, freezer, 6 * 60)
    assert len(backend.called("PUT", "/context")) == 2


async def test_unavailable_and_back(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    backend: Backend,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An outage is logged once, not as an error, and so is its end."""
    caplog.set_level(logging.INFO)
    caplog.clear()
    backend.error = aiohttp.ClientConnectionError("SYNTHETIC")
    for _ in range(3):
        await poll(hass, freezer)
        assert hass.states.get(STATUS).state == "unavailable"
    lines = [
        r
        for r in caplog.records
        if DOMAIN in r.name and "unavailable" in r.getMessage()
    ]
    assert len(lines) == 1
    assert lines[0].levelno == logging.INFO

    backend.error = None
    await poll(hass, freezer)
    assert hass.states.get(STATUS).state == "bereit"
    assert caplog.text.count("data recovered") == 1
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "answer",
    [
        (500, {"message": "Interner Fehler"}),
        (200, b"<html>"),
        (200, ["unexpected"]),
        (502, ["unexpected"]),
        (200, b" " * 2_000_001),
    ],
    ids=["status", "no-json", "list", "error-list", "too-big"],
)
async def test_unusable_answer(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    backend: Backend,
    freezer: FrozenDateTimeFactory,
    answer: tuple[int, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A strange answer makes the entities unavailable, without a traceback."""
    good = backend.answers["GET", "/status"]
    backend.answers["GET", "/status"] = answer
    await poll(hass, freezer)
    assert hass.states.get(STATUS).state == "unavailable"
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert errors[0].exc_info is None
    backend.answers["GET", "/status"] = good
    await poll(hass, freezer)
    assert hass.states.get(STATUS).state == "bereit"


async def test_refused_secret_starts_reauth(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    backend: Backend,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A changed secret is noticed while Home Assistant runs."""
    backend.secrets = {"new-secret"}
    await poll(hass, freezer)
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == "reauth"
    assert flow["context"]["entry_id"] == loaded.entry_id


async def test_refused_context_does_not_block(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    backend: Backend,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The suggestions load, even if the backend can't use the context."""
    backend.answers["PUT", "/context"] = (422, {"message": "Eingaben ungültig"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(STATUS).state == "bereit"
    assert "refused the home and weather context: Eingaben ungültig" in caplog.text


async def test_no_home_zone(
    hass: HomeAssistant, entry: MockConfigEntry, backend: Backend
) -> None:
    """Without coordinates, the backend keeps its own starting point."""
    hass.config_entries.async_update_entry(
        entry, options={**OPTIONS, "home_zone": "zone.gone"}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert backend.called("PUT", "/context") == [{"weather": [], "weather_source": ""}]


async def test_forecast(
    hass: HomeAssistant, with_weather: MockConfigEntry, backend: Backend
) -> None:
    """The next 14 days are sent, reduced to what the backend knows."""
    hass.states.async_set("weather.home", "rainy")
    calls = mock_forecast(hass, {"weather.home": {"forecast": [FORECAST] * 20}})
    assert await hass.config_entries.async_setup(with_weather.entry_id)
    assert calls == [{"entity_id": "weather.home", "type": "daily"}]
    (context,) = backend.called("PUT", "/context")
    expected = {k: v for k, v in FORECAST.items() if k != "wind_speed"}
    assert context["weather"] == [expected] * 14
    assert context["weather_source"] == "weather.home"
    assert "weather_updated" in context


async def test_weather_entity_appears_later(
    hass: HomeAssistant,
    with_weather: MockConfigEntry,
    backend: Backend,
    freezer: FrozenDateTimeFactory,
) -> None:
    """After a restart, the forecast follows as soon as the entity is there."""
    calls = mock_forecast(hass, {"weather.home": {"forecast": [FORECAST]}})
    hass.states.async_set("weather.home", "unavailable")
    assert await hass.config_entries.async_setup(with_weather.entry_id)
    await poll(hass, freezer)
    assert calls == []
    assert len(backend.called("PUT", "/context")) == 1

    hass.states.async_set("weather.home", "rainy")
    await poll(hass, freezer)
    await poll(hass, freezer)
    assert len(calls) == 1
    contexts = backend.called("PUT", "/context")
    assert len(contexts) == 2
    assert contexts[1]["weather"][0]["condition"] == "rainy"


@pytest.mark.parametrize(
    "result",
    [
        HomeAssistantError("SYNTHETIC"),
        KeyError("SYNTHETIC"),
        {},
        {"weather.home": {"forecast": None}},
    ],
    ids=["ha-error", "foreign-bug", "empty", "none"],
)
async def test_forecast_fails(
    hass: HomeAssistant,
    with_weather: MockConfigEntry,
    backend: Backend,
    result: Any,
) -> None:
    """The weather is optional, whatever goes wrong with it."""
    hass.states.async_set("weather.home", "rainy")
    mock_forecast(hass, result)
    assert await hass.config_entries.async_setup(with_weather.entry_id)
    assert with_weather.state is ConfigEntryState.LOADED
    (context,) = backend.called("PUT", "/context")
    assert "weather" not in context
    assert "home_lat" in context


async def test_outdated_backend(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    backend: Backend,
    freezer: FrozenDateTimeFactory,
    issue_registry: ir.IssueRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """An old backend raises an issue until it is updated."""
    issue_id = f"outdated_backend_{loaded.entry_id}"
    assert issue_registry.async_get_issue(DOMAIN, issue_id) is None

    backend.data("GET", "/status")["version"] = "0.4.0"
    await poll(hass, freezer)
    issue = issue_registry.async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_placeholders == {"version": "0.4.0", "minimum": "0.5.0"}
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, loaded.entry_id), loaded.entry_id
    )
    assert device is not None
    assert device.sw_version == "0.4.0"

    backend.data("GET", "/status")["version"] = "0.5.3"
    await poll(hass, freezer)
    assert issue_registry.async_get_issue(DOMAIN, issue_id) is None
