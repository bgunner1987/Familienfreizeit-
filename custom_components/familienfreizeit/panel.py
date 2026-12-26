"""Serve the card, and show one panel in the sidebar per config entry."""

from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.util.hass_dict import HassKey

from .const import ASSET_URL, DOMAIN, STATIC_URL
from .coordinator import FamilienfreizeitConfigEntry

# Panel path per config entry. It outlives runtime_data, see async_show_panel.
DATA_PANELS: HassKey[dict[str, str]] = HassKey(f"{DOMAIN}_panels")


async def async_serve_card(hass: HomeAssistant) -> None:
    """Serve the script of the card; a static path can't be removed again."""
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                STATIC_URL, str(Path(__file__).parent / "frontend"), cache_headers=False
            )
        ]
    )


async def async_show_panel(
    hass: HomeAssistant, entry: FamilienfreizeitConfigEntry
) -> None:
    """Show the panel and load the card, also while the Pi is still offline.

    The panel stays while Home Assistant retries the setup, so it can say that the
    backend is offline. It goes away once the entry is unloaded.
    """
    panels = hass.data.setdefault(DATA_PANELS, {})
    if entry.entry_id in panels:
        return
    frontend.add_extra_js_url(hass, ASSET_URL)
    path = (
        f"{DOMAIN}-{entry.entry_id}"
        if frontend.async_panel_exists(hass, DOMAIN)
        else DOMAIN
    )
    panels[entry.entry_id] = path
    await panel_custom.async_register_panel(
        hass,
        webcomponent_name="familienfreizeit-panel",
        frontend_url_path=path,
        sidebar_title="Familienfreizeit",
        sidebar_icon="mdi:calendar-heart",
        module_url=ASSET_URL,
        config={"entry_id": entry.entry_id},
        require_admin=False,
    )

    shown = True

    @callback
    def remove_panel_when_unloaded() -> None:
        nonlocal shown
        # Home Assistant may call this again before it is unsubscribed.
        if entry.state is not ConfigEntryState.NOT_LOADED or not shown:
            return
        shown = False
        frontend.async_remove_panel(hass, panels.pop(entry.entry_id))
        if not panels:
            frontend.remove_extra_js_url(hass, ASSET_URL)
        # Not right now: Home Assistant is iterating over the listeners.
        hass.loop.call_soon(unsubscribe)

    unsubscribe = entry.async_on_state_change(remove_panel_when_unloaded)
