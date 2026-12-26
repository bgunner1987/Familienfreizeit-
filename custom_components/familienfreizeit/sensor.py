"""Sensors about the suggestions and the backend."""

from datetime import datetime
from typing import Any, override

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import Coordinator, FamilienfreizeitConfigEntry
from .entity import FFEntity

PARALLEL_UPDATES = 0

# These states are used in automations, so they stay as they are.
STATE_READY = "bereit"
STATE_RUNNING = "läuft"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FamilienfreizeitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [StatusSensor(coordinator), AISensor(coordinator), UpdatedSensor(coordinator)]
    )


class StatusSensor(FFEntity, SensorEntity):
    """Whether the backend is reading sources, and how many suggestions there are."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [STATE_READY, STATE_RUNNING]

    def __init__(self, coordinator: Coordinator) -> None:
        """Set the key of the entity."""
        super().__init__(coordinator, "status")

    @property
    @override
    def native_value(self) -> str:
        """Return if a job is waiting or running."""
        jobs = self.coordinator.data.get("jobs", [])
        if any(job["state"] in {"queued", "running"} for job in jobs):
            return STATE_RUNNING
        return STATE_READY

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the numbers behind the status, and the entry ID for the card."""
        data = self.coordinator.data
        return {
            "entry_id": self.coordinator.config_entry.entry_id,
            "vorschlaege": len(data["week"].get("items", [])),
            "quellenfehler": data.get("source_errors", 0),
        }


class AISensor(FFEntity, SensorEntity):
    """How the backend picks the suggestions; a fixed text in current versions."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: Coordinator) -> None:
        """Set the key of the entity."""
        super().__init__(coordinator, "ai")

    @property
    @override
    def native_value(self) -> str | None:
        """Return the text of the backend."""
        return self.coordinator.data.get("ai")


class UpdatedSensor(FFEntity, SensorEntity):
    """When the backend last published suggestions."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: Coordinator) -> None:
        """Set the key of the entity."""
        super().__init__(coordinator, "updated")

    @property
    @override
    def native_value(self) -> datetime | None:
        """Return the time, unknown before the first publication."""
        value = self.coordinator.data.get("last_publication")
        return dt_util.parse_datetime(value) if value else None
