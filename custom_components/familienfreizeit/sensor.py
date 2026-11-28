from datetime import datetime
from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from .const import DOMAIN
from .entity import FFEntity


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([StatusSensor(coordinator), AISensor(coordinator), UpdatedSensor(coordinator)])


class StatusSensor(FFEntity, SensorEntity):
    _attr_name = "Status"
    _attr_icon = "mdi:calendar-heart"

    def __init__(self, coordinator):
        super().__init__(coordinator, "status")

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        jobs = data.get("jobs", [])
        return "läuft" if any(j["state"] in {"queued", "running"} for j in jobs) else "bereit"

    @property
    def extra_state_attributes(self):
        d = self.coordinator.data or {}
        return {
            "entry_id": self.coordinator.entry.entry_id,
            "vorschlaege": len(d.get("week", {}).get("items", [])),
            "quellenfehler": d.get("source_errors", 0),
        }


class AISensor(FFEntity, SensorEntity):
    _attr_name = "KI-Status"
    _attr_icon = "mdi:brain"

    def __init__(self, coordinator):
        super().__init__(coordinator, "ai")

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get("ai", "unbekannt")


class UpdatedSensor(FFEntity, SensorEntity):
    _attr_name = "Letzte Veröffentlichung"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator):
        super().__init__(coordinator, "updated")

    @property
    def native_value(self):
        value = (self.coordinator.data or {}).get("last_publication")
        return datetime.fromisoformat(value) if value else None
