from .const import DOMAIN


async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = hass.data[DOMAIN].get(entry.entry_id)
    if not coordinator:
        return {"status": "unloaded"}
    try:
        return await coordinator.client.request("GET", "/diagnostics")
    except Exception:
        return {"status": "backend_unavailable", "last_update_success": coordinator.last_update_success}
