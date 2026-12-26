"""Base entity of all platforms."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import Coordinator


class FFEntity(CoordinatorEntity[Coordinator]):
    """Entity of one backend; the key is part of the unique ID and never changes."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: Coordinator, key: str) -> None:
        """Group all entities under the service device of the config entry."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            entry_type=DeviceEntryType.SERVICE,
            name="Familienfreizeit",
            manufacturer="Lokales Familienprojekt",
            model="Wochenendplaner",
            sw_version=coordinator.data.get("version"),
        )
