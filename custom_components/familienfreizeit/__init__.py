"""Manual-install HA integration, local frontend assets and a complete custom panel."""

from pathlib import Path
import voluptuous as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.exceptions import HomeAssistantError
from .client import BackendError, Client
from .const import ASSET_URL, CONF_SECRET, CONF_URL, DOMAIN, PLATFORMS
from .coordinator import Coordinator
from .websocket import ws_request


async def async_setup(hass, config):
    hass.data.setdefault(DOMAIN, {})
    return True


async def async_setup_entry(hass, entry):
    data = hass.data.setdefault(DOMAIN, {})
    options = {**entry.data, **entry.options}
    client = Client(async_get_clientsession(hass), options[CONF_URL], options[CONF_SECRET])
    coordinator = Coordinator(hass, client, entry)
    # Install while Pi is offline too: assets and panel provide an honest offline state.
    try:
        await coordinator.async_refresh()
    except BackendError:
        pass
    data[entry.entry_id] = coordinator
    if not data.get("assets_registered"):
        await hass.http.async_register_static_paths(
            [StaticPathConfig("/familienfreizeit-static", str(Path(__file__).parent / "frontend"), cache_headers=False)]
        )
        frontend.add_extra_js_url(hass, ASSET_URL)
        websocket_api.async_register_command(hass, ws_request)
        data["assets_registered"] = True
    panel_path = "familienfreizeit" if not data.get("panel_owner") else "familienfreizeit-" + entry.entry_id
    await panel_custom.async_register_panel(
        hass,
        webcomponent_name="familienfreizeit-panel",
        frontend_url_path=panel_path,
        sidebar_title="Familienfreizeit",
        sidebar_icon="mdi:calendar-heart",
        module_url=ASSET_URL,
        config={"entry_id": entry.entry_id},
        require_admin=False,
    )
    data["panel_owner"] = data.get("panel_owner", entry.entry_id)
    data["panel_" + entry.entry_id] = panel_path
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    if not hass.services.has_service(DOMAIN, "refresh"):

        async def refresh(call):
            eid = call.data.get("entry_id") or data.get("panel_owner")
            target = data.get(eid)
            if not target:
                raise HomeAssistantError("Integration nicht verfügbar")
            if call.context.user_id:
                user = await hass.auth.async_get_user(call.context.user_id)
                if not user or not user.is_admin:
                    raise HomeAssistantError("Adminrechte erforderlich")
            try:
                await target.client.request("POST", "/refresh", {"kind": "manual"})
                await target.async_request_refresh()
            except BackendError as exc:
                raise HomeAssistantError(str(exc)) from exc

        hass.services.async_register(DOMAIN, "refresh", refresh, schema=vol.Schema({vol.Optional("entry_id"): str}))
    return True


async def async_reload_entry(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry):
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        data = hass.data[DOMAIN]
        data.pop(entry.entry_id, None)
        panel = data.pop("panel_" + entry.entry_id, None)
        if panel:
            frontend.async_remove_panel(hass, panel)
        if data.get("panel_owner") == entry.entry_id:
            data.pop("panel_owner", None)
        if not any(hasattr(value, "client") for value in data.values()):
            hass.services.async_remove(DOMAIN, "refresh")
    return unloaded
