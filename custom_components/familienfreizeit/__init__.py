"""Weekend planner of the own Pi backend, with a local card and a sidebar panel."""

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .client import Client
from .const import CONF_SECRET, CONF_URL, DOMAIN, PLATFORMS
from .coordinator import Coordinator, FamilienfreizeitConfigEntry
from .panel import async_serve_card, async_show_panel
from .services import async_setup_services
from .websocket import ws_request

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register everything that exists once per Home Assistant run."""
    await async_serve_card(hass)
    websocket_api.async_register_command(hass, ws_request)
    async_setup_services(hass)
    return True


async def async_migrate_entry(
    hass: HomeAssistant, entry: FamilienfreizeitConfigEntry
) -> None:
    """Keep the connection in the data and everything optional in the options.

    Up to 1.1 the options could override the connection, so they win here.
    """
    if entry.version == 1 and entry.minor_version < 2:
        merged = {**entry.data, **entry.options}
        connection = {key: merged.pop(key) for key in (CONF_URL, CONF_SECRET)}
        hass.config_entries.async_update_entry(
            entry, data=connection, options=merged, minor_version=2
        )


async def async_setup_entry(
    hass: HomeAssistant, entry: FamilienfreizeitConfigEntry
) -> None:
    """Connect to the backend; the panel is there even if that fails."""
    await async_show_panel(hass, entry)
    client = Client(
        async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_SECRET]
    )
    coordinator = Coordinator(hass, client, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(
    hass: HomeAssistant, entry: FamilienfreizeitConfigEntry
) -> None:
    """Unload the entities; the panel follows once the entry is unloaded."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
