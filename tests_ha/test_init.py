"""Setup, retries, migration, unloading, the panel and the script of the card."""

from datetime import timedelta
import json
import logging
from pathlib import Path

import aiohttp
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.familienfreizeit import const
from custom_components.familienfreizeit.const import ASSET_URL, DOMAIN
from homeassistant.components import frontend
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .conftest import INSTANCE, OPTIONS, SECRET, URL, Backend

COMPONENT = Path(const.__file__).parent


def card_loaded(hass: HomeAssistant) -> bool:
    """Return if the frontend loads the script of the card on every page."""
    return ASSET_URL in hass.data[frontend.DATA_EXTRA_MODULE_URL].urls


async def test_load_reload_unload(
    hass: HomeAssistant, loaded: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    """The panel survives a reload and goes with the entry, without warnings."""
    assert loaded.state is ConfigEntryState.LOADED
    panel = hass.data[frontend.DATA_PANELS][DOMAIN]
    assert panel.config["entry_id"] == loaded.entry_id
    assert panel.config["_panel_custom"]["module_url"] == ASSET_URL
    assert panel.require_admin is False
    assert card_loaded(hass)

    for _ in range(2):
        assert await hass.config_entries.async_reload(loaded.entry_id)
        assert loaded.state is ConfigEntryState.LOADED
        assert frontend.async_panel_exists(hass, DOMAIN)
        assert card_loaded(hass)

    assert await hass.config_entries.async_unload(loaded.entry_id)
    assert loaded.state is ConfigEntryState.NOT_LOADED
    assert not frontend.async_panel_exists(hass, DOMAIN)
    assert not card_loaded(hass)
    assert hass.states.get("select.familienfreizeit_company").state == "unavailable"
    await hass.async_block_till_done()
    assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []


async def test_second_entry_gets_its_own_panel(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    """Unloading one backend leaves the panel of the other one alone."""
    second = MockConfigEntry(
        domain=DOMAIN,
        unique_id="second",
        minor_version=2,
        data=loaded.data,
        options=OPTIONS,
    )
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    path = f"{DOMAIN}-{second.entry_id}"
    assert hass.data[frontend.DATA_PANELS][path].config["entry_id"] == second.entry_id

    assert await hass.config_entries.async_unload(second.entry_id)
    assert not frontend.async_panel_exists(hass, path)
    assert frontend.async_panel_exists(hass, DOMAIN)
    assert card_loaded(hass)


async def test_offline_at_start(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    backend: Backend,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The panel is there while the setup is retried, and the retry works."""
    backend.error = aiohttp.ClientConnectionError("SYNTHETIC")
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.error_reason_translation_key == "backend_unreachable"
    assert frontend.async_panel_exists(hass, DOMAIN)
    assert card_loaded(hass)

    backend.error = None
    freezer.tick(timedelta(minutes=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert list(hass.data[frontend.DATA_PANELS]).count(DOMAIN) == 1
    assert "Overwriting panel" not in caplog.text


async def test_disable_while_offline_removes_panel(
    hass: HomeAssistant, entry: MockConfigEntry, backend: Backend
) -> None:
    """The panel does not outlive an entry that never loaded."""
    backend.error = TimeoutError()
    await hass.config_entries.async_setup(entry.entry_id)
    assert frontend.async_panel_exists(hass, DOMAIN)
    await hass.config_entries.async_set_disabled_by(
        entry.entry_id, ConfigEntryDisabler.USER
    )
    await hass.async_block_till_done()
    assert not frontend.async_panel_exists(hass, DOMAIN)
    assert not card_loaded(hass)


async def test_remove_while_offline(
    hass: HomeAssistant, entry: MockConfigEntry, backend: Backend
) -> None:
    """Removing the entry removes the panel, and adding it again works."""
    backend.error = TimeoutError()
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not frontend.async_panel_exists(hass, DOMAIN)

    backend.error = None
    again = MockConfigEntry(
        domain=DOMAIN, minor_version=2, data=entry.data, options=OPTIONS
    )
    again.add_to_hass(hass)
    assert await hass.config_entries.async_setup(again.entry_id)
    assert frontend.async_panel_exists(hass, DOMAIN)
    assert card_loaded(hass)


async def test_script_is_served(
    hass: HomeAssistant, loaded: MockConfigEntry, hass_client: ClientSessionGenerator
) -> None:
    """The versioned URL returns the script of the card."""
    client = await hass_client()
    response = await client.get(ASSET_URL)
    assert response.status == 200
    assert 'customElements.define("familienfreizeit-card"' in await response.text()


def test_versions_match() -> None:
    """Browsers only load a new card if the version in the URL changes."""
    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    script = (COMPONENT / "frontend/familienfreizeit.js").read_text()
    assert manifest["version"] == const.VERSION
    assert f'const VERSION = "{const.VERSION}"' in script
    assert f'const MIN_BACKEND = "{const.MIN_BACKEND_VERSION}"' in script


def test_translations_match() -> None:
    """Every language has the same keys."""

    def keys(value: object, prefix: str = "") -> set[str]:
        if not isinstance(value, dict):
            return {prefix}
        return {k for key, v in value.items() for k in keys(v, f"{prefix}.{key}")}

    strings = json.loads((COMPONENT / "strings.json").read_text())
    english = json.loads((COMPONENT / "translations/en.json").read_text())
    german = json.loads((COMPONENT / "translations/de.json").read_text())
    assert strings == english
    assert keys(german) == keys(english)


async def test_migrate_entry_of_version_0_5(
    hass: HomeAssistant, backend: Backend
) -> None:
    """Changed options win, entity IDs stay, and nothing is lost."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=INSTANCE,
        version=1,
        minor_version=1,
        data={
            "backend_url": "http://192.168.1.99:8766",
            "service_secret": "old-secret",
            "home_zone": "zone.home",
            "weather_entity": "",
            "mode": "with_child",
        },
        options={
            "backend_url": URL,
            "service_secret": SECRET,
            "home_zone": "zone.home",
            "weather_entity": "weather.home",
            "mode": "adults",
        },
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_ai",
        config_entry=entry,
        suggested_object_id="familienfreizeit_ki_status",
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED
    assert (entry.version, entry.minor_version) == (1, 2)
    assert entry.data == {"backend_url": URL, "service_secret": SECRET}
    assert entry.options == {
        "home_zone": "zone.home",
        "weather_entity": "weather.home",
        "mode": "adults",
    }
    # Disabled by default only counts for new entities.
    assert old.entity_id == "sensor.familienfreizeit_ki_status"
    assert hass.states.get(old.entity_id).state.startswith("Regelbasiert")


async def test_migrate_entry_without_options(
    hass: HomeAssistant, backend: Backend
) -> None:
    """An entry whose options were never opened keeps its settings."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        minor_version=1,
        data={
            "backend_url": URL,
            "service_secret": SECRET,
            "home_zone": "zone.home",
            "weather_entity": "",
            "mode": "flexible",
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.data == {"backend_url": URL, "service_secret": SECRET}
    assert entry.options["mode"] == "flexible"
    assert hass.states.get("select.familienfreizeit_company").state == "Flexibel"


async def test_device(
    hass: HomeAssistant, loaded: MockConfigEntry, device_registry: dr.DeviceRegistry
) -> None:
    """All entities belong to one service, with the version of the backend."""
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, loaded.entry_id), loaded.entry_id
    )
    assert device is not None
    assert device.entry_type is dr.DeviceEntryType.SERVICE
    assert device.sw_version == "0.5.3"
