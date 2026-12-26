"""Diagnostics of the entry and the backend, without secrets and addresses."""

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .client import BackendError
from .const import CONF_SECRET, CONF_URL
from .coordinator import FamilienfreizeitConfigEntry

TO_REDACT = {CONF_SECRET, CONF_URL}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: FamilienfreizeitConfigEntry
) -> dict[str, Any]:
    """Return what helps to find a problem."""
    config = {
        "data": async_redact_data(entry.data, TO_REDACT),
        "options": dict(entry.options),
    }
    if entry.state is not ConfigEntryState.LOADED:
        return {**config, "backend": {"status": "unloaded"}}
    coordinator = entry.runtime_data
    try:
        backend = await coordinator.client.request("GET", "/diagnostics")
    except BackendError as err:
        backend = {"status": "backend_unavailable", "error": str(err)}
    return {
        **config,
        "last_update_success": coordinator.last_update_success,
        "mode": coordinator.mode,
        "context_at": coordinator.context_at,
        "backend": backend,
    }
