from homeassistant.components.select import SelectEntity
from .const import DOMAIN
from .entity import FFEntity

MODES = {"Mit Kind": "with_child", "Ohne Kind": "adults", "Flexibel": "flexible"}
VEHICLES = {"Verbrenner": "combustion", "Elektroauto": "electric"}


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ModeSelect(coordinator), VehicleSelect(coordinator)])


class ModeSelect(FFEntity, SelectEntity):
    _attr_name = "Begleitung"
    _attr_options = list(MODES)
    _attr_icon = "mdi:account-group"

    def __init__(self, coordinator):
        super().__init__(coordinator, "mode")

    @property
    def current_option(self):
        return next((k for k, v in MODES.items() if v == self.coordinator.mode), "Mit Kind")

    async def async_select_option(self, option):
        self.coordinator.mode = MODES[option]
        await self.coordinator.async_request_refresh()


class VehicleSelect(FFEntity, SelectEntity):
    """Which car the trip costs are calculated for (stored in the backend profile)."""

    _attr_name = "Fahrzeug"
    _attr_options = list(VEHICLES)

    def __init__(self, coordinator):
        super().__init__(coordinator, "vehicle")

    @property
    def icon(self):
        return "mdi:car-electric" if self._value() == "electric" else "mdi:car"

    def _value(self):
        return (self.coordinator.data or {}).get("vehicle", "combustion")

    @property
    def current_option(self):
        return next((k for k, v in VEHICLES.items() if v == self._value()), "Verbrenner")

    async def async_select_option(self, option):
        prefs = await self.coordinator.client.request("GET", "/preferences")
        prefs["vehicle"] = VEHICLES[option]
        await self.coordinator.client.request("PUT", "/preferences", prefs)
        await self.coordinator.async_request_refresh()
