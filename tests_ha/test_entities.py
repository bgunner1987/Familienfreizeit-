"""States and actions of the entities, the refresh action and diagnostics."""

import aiohttp
import pytest
from pytest_homeassistant.common import MockConfigEntry, MockUser
from pytest_homeassistant.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.familienfreizeit.const import DOMAIN
from homeassistant.const import EntityCategory
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers import entity_registry as er

from .conftest import OPTIONS, SECRET, URL, Backend

BUTTON = "button.familienfreizeit_check_again"
MODE = "select.familienfreizeit_company"
VEHICLE = "select.familienfreizeit_vehicle"


async def select(hass: HomeAssistant, entity_id: str, option: str) -> None:
    """Choose an option."""
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id, "option": option},
        blocking=True,
    )


async def test_registry(
    hass: HomeAssistant, loaded: MockConfigEntry, entity_registry: er.EntityRegistry
) -> None:
    """Unique IDs are the ones of all earlier versions."""
    entries = er.async_entries_for_config_entry(entity_registry, loaded.entry_id)
    assert {
        e.unique_id.removeprefix(f"{loaded.entry_id}_"): (
            e.domain,
            e.entity_category,
            e.disabled,
        )
        for e in entries
    } == {
        "status": ("sensor", None, False),
        "ai": ("sensor", EntityCategory.DIAGNOSTIC, True),
        "updated": ("sensor", EntityCategory.DIAGNOSTIC, False),
        "refresh": ("button", None, False),
        "mode": ("select", None, False),
        "vehicle": ("select", EntityCategory.CONFIG, False),
    }


async def test_sensors(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """States and attributes that automations use."""
    status = hass.states.get("sensor.familienfreizeit_status")
    assert status.state == "bereit"
    assert status.attributes["entry_id"] == loaded.entry_id
    assert status.attributes["vorschlaege"] == 2
    assert status.attributes["quellenfehler"] == 2
    updated = hass.states.get("sensor.familienfreizeit_last_publication")
    assert updated.state == "2026-12-21T07:00:05+00:00"


async def test_empty_backend(
    hass: HomeAssistant, entry: MockConfigEntry, backend: Backend
) -> None:
    """Before the first run, single values are unknown."""
    backend.answers["GET", "/status"] = (200, {"last_publication": None})
    backend.answers["GET", "/current-week"] = (200, {})
    assert await hass.config_entries.async_setup(entry.entry_id)
    status = hass.states.get("sensor.familienfreizeit_status")
    assert status.state == "bereit"
    assert status.attributes["vorschlaege"] == 0
    updated = hass.states.get("sensor.familienfreizeit_last_publication")
    assert updated.state == "unknown"
    assert hass.states.get(VEHICLE).state == "Verbrenner"


async def test_mode(
    hass: HomeAssistant, loaded: MockConfigEntry, backend: Backend
) -> None:
    """The mode changes at once, also while the refresh is still waiting."""
    assert hass.states.get(MODE).state == "Mit Kind"
    for option, mode in (("Ohne Kind", "adults"), ("Flexibel", "flexible")):
        await select(hass, MODE, option)
        assert hass.states.get(MODE).state == option
        assert loaded.runtime_data.mode == mode
    assert ("GET", "/current-week", {"mode": "adults"}) in [
        call[:3] for call in backend.calls
    ]


async def test_vehicle(
    hass: HomeAssistant, loaded: MockConfigEntry, backend: Backend
) -> None:
    """The rest of the profile stays as it is."""
    backend.data("GET", "/status")["vehicle"] = "electric"
    await select(hass, VEHICLE, "Elektroauto")
    await hass.async_block_till_done()
    assert backend.called("PUT", "/preferences") == [
        {"vehicle": "electric", "interests": "SYNTHETIC"}
    ]
    assert hass.states.get(VEHICLE).state == "Elektroauto"


async def test_vehicle_fails(
    hass: HomeAssistant, loaded: MockConfigEntry, backend: Backend
) -> None:
    """The user sees why the vehicle did not change."""
    backend.answers["PUT", "/preferences"] = (422, {"message": "Eingaben ungültig"})
    with pytest.raises(HomeAssistantError) as error:
        await select(hass, VEHICLE, "Elektroauto")
    assert error.value.translation_key == "backend_error"
    assert error.value.translation_placeholders == {"error": "Eingaben ungültig"}
    assert hass.states.get(VEHICLE).state == "Verbrenner"


async def press(hass: HomeAssistant, context: Context | None = None) -> None:
    """Press the button."""
    await hass.services.async_call(
        "button", "press", {"entity_id": BUTTON}, blocking=True, context=context
    )


async def test_button(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    backend: Backend,
    hass_admin_user: MockUser,
    hass_read_only_user: MockUser,
) -> None:
    """Automations and administrators can start a run, other users can't."""
    await press(hass)
    await press(hass, Context(user_id=hass_admin_user.id))
    assert backend.called("POST", "/refresh") == [{"kind": "manual"}] * 2

    hass_read_only_user.mock_policy({"entities": True})
    with pytest.raises(HomeAssistantError) as error:
        await press(hass, Context(user_id=hass_read_only_user.id))
    assert error.value.translation_key == "admin_required"
    assert len(backend.called("POST", "/refresh")) == 2


async def test_button_fails(
    hass: HomeAssistant, loaded: MockConfigEntry, backend: Backend
) -> None:
    """A running job is reported."""
    message = "Ein eigener Job läuft bereits"
    backend.answers["POST", "/refresh"] = (409, {"message": message})
    with pytest.raises(HomeAssistantError, match=message):
        await press(hass)


async def test_action(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    backend: Backend,
    hass_admin_user: MockUser,
    hass_read_only_user: MockUser,
) -> None:
    """The action works with and without an entry ID, for administrators."""
    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    await hass.services.async_call(
        DOMAIN,
        "refresh",
        {"entry_id": loaded.entry_id},
        blocking=True,
        context=Context(user_id=hass_admin_user.id),
    )
    assert backend.called("POST", "/refresh") == [{"kind": "manual"}] * 2
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            "refresh",
            {},
            blocking=True,
            context=Context(user_id=hass_read_only_user.id),
        )
    backend.error = aiohttp.ClientConnectionError("SYNTHETIC")
    with pytest.raises(HomeAssistantError, match="nicht erreichbar"):
        await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)


async def test_action_without_loaded_entry(
    hass: HomeAssistant, loaded: MockConfigEntry, backend: Backend
) -> None:
    """The action stays registered, and says what is wrong."""
    with pytest.raises(ServiceValidationError) as error:
        await hass.services.async_call(
            DOMAIN, "refresh", {"entry_id": "unknown"}, blocking=True
        )
    assert error.value.translation_key == "service_config_entry_not_found"

    assert await hass.config_entries.async_unload(loaded.entry_id)
    for data, key in (
        ({"entry_id": loaded.entry_id}, "service_config_entry_not_loaded"),
        ({}, "not_loaded"),
    ):
        with pytest.raises(ServiceValidationError) as error:
            await hass.services.async_call(DOMAIN, "refresh", data, blocking=True)
        assert error.value.translation_key == key
    assert backend.called("POST", "/refresh") == []


async def test_diagnostics(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    backend: Backend,
    hass_client: ClientSessionGenerator,
) -> None:
    """Diagnostics work online and offline, and never contain the connection."""
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded)
    assert result["data"] == {
        "backend_url": "**REDACTED**",
        "service_secret": "**REDACTED**",
    }
    assert result["options"] == OPTIONS
    assert result["backend"] == {"version": "0.5.3", "schema": 1}

    backend.error = aiohttp.ClientConnectionError("SYNTHETIC")
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded)
    assert result["backend"]["status"] == "backend_unavailable"
    assert SECRET not in str(result)
    assert URL not in str(result)

    # Diagnostics matter most when the setup fails.
    await hass.config_entries.async_reload(loaded.entry_id)
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded)
    assert result["backend"] == {"status": "unloaded"}
    assert SECRET not in str(result)
