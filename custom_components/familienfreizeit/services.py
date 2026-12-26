"""The refresh action."""

import probatio

from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import service

from .const import DOMAIN
from .coordinator import FamilienfreizeitConfigEntry

ATTR_ENTRY_ID = "entry_id"
SERVICE_REFRESH = "refresh"
SERVICE_REFRESH_SCHEMA = probatio.Schema({probatio.Optional(ATTR_ENTRY_ID): str})


async def _async_refresh(call: ServiceCall) -> None:
    """Start a run on the given backend, or on the first one that is loaded."""
    entry: FamilienfreizeitConfigEntry
    if entry_id := call.data.get(ATTR_ENTRY_ID):
        entry = service.async_get_config_entry(call.hass, DOMAIN, entry_id)
    elif loaded := call.hass.config_entries.async_loaded_entries(DOMAIN):
        entry = loaded[0]
    else:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_loaded"
        )
    await entry.runtime_data.async_start_refresh()


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions of the integration."""
    service.async_register_admin_service(
        hass, DOMAIN, SERVICE_REFRESH, _async_refresh, schema=SERVICE_REFRESH_SCHEMA
    )
