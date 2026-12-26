"""Selects for the family mode and the vehicle of the trip costs."""

from typing import override

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import Coordinator, FamilienfreizeitConfigEntry
from .entity import FFEntity

PARALLEL_UPDATES = 1

# The options are used in automations and dashboards, so they stay as they are.
MODES = {"Mit Kind": "with_child", "Ohne Kind": "adults", "Flexibel": "flexible"}
VEHICLES = {"Verbrenner": "combustion", "Elektroauto": "electric"}


def _label(options: dict[str, str], value: str) -> str | None:
    """Return the option shown for a value of the backend."""
    return next((label for label, key in options.items() if key == value), None)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FamilienfreizeitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add both selects."""
    coordinator = entry.runtime_data
    async_add_entities([ModeSelect(coordinator), VehicleSelect(coordinator)])


class ModeSelect(FFEntity, SelectEntity):
    """Who comes along; selects which suggestions the status sensor counts."""

    _attr_options = list(MODES)

    def __init__(self, coordinator: Coordinator) -> None:
        """Set the key of the entity."""
        super().__init__(coordinator, "mode")

    @property
    @override
    def current_option(self) -> str | None:
        """Return the family mode."""
        return _label(MODES, self.coordinator.mode)

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the mode until the next restart, and load the suggestions for it."""
        self.coordinator.mode = MODES[option]
        # The refresh can be delayed for some seconds; don't jump back until then.
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()


class VehicleSelect(FFEntity, SelectEntity):
    """Which car the trip costs are calculated for (stored in the backend profile)."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(VEHICLES)

    def __init__(self, coordinator: Coordinator) -> None:
        """Set the key of the entity."""
        super().__init__(coordinator, "vehicle")

    @property
    @override
    def current_option(self) -> str | None:
        """Return the vehicle; backends before 0.5.1 only know the first one."""
        return _label(VEHICLES, self.coordinator.data.get("vehicle", "combustion"))

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the vehicle in the profile, which can only be saved as a whole."""
        prefs = await self.coordinator.async_command("GET", "/preferences")
        prefs["vehicle"] = VEHICLES[option]
        await self.coordinator.async_command("PUT", "/preferences", prefs)
        await self.coordinator.async_request_refresh()
