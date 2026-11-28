"""Read polling and optional locally forwarded HA home/weather context."""

from datetime import datetime, timedelta, timezone
import logging
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .client import BackendError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class Coordinator(DataUpdateCoordinator):
    def __init__(self, hass, client, entry):
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=timedelta(minutes=2))
        self.client, self.entry = client, entry
        self.mode = {**entry.data, **entry.options}.get("mode", "with_child")
        self.context_at = None

    async def async_send_context(self):
        options = {**self.entry.data, **self.entry.options}
        zone = self.hass.states.get(options.get("home_zone", "zone.home"))
        payload = {}
        if zone and zone.attributes.get("latitude") is not None and zone.attributes.get("longitude") is not None:
            payload.update(
                {
                    "home_lat": zone.attributes["latitude"],
                    "home_lon": zone.attributes["longitude"],
                    "home_label": "HA-Heimzone (lokal)",
                }
            )
        weather = options.get("weather_entity", "")
        if weather and self.hass.states.get(weather):
            try:
                forecast = await self.hass.services.async_call(
                    "weather",
                    "get_forecasts",
                    {"entity_id": weather, "type": "daily"},
                    blocking=True,
                    return_response=True,
                )
                values = (forecast or {}).get(weather, {}).get("forecast", [])[:14]
                payload.update(
                    {
                        "weather": [
                            {
                                k: v
                                for k, v in f.items()
                                if k in {"datetime", "condition", "temperature", "templow", "precipitation_probability"}
                            }
                            for f in values
                        ],
                        "weather_source": weather,
                        "weather_updated": datetime.now(timezone.utc).isoformat(),
                    }
                )
            except Exception:
                _LOGGER.debug("Optionale HA-Wetterprognose nicht verfügbar")
        if payload:
            await self.client.request("PUT", "/context", payload)
        self.context_at = datetime.now(timezone.utc)

    async def _async_update_data(self):
        try:
            if not self.context_at or datetime.now(timezone.utc) - self.context_at > timedelta(hours=6):
                await self.async_send_context()
            data = await self.client.request("GET", "/status")
            data["week"] = await self.client.request("GET", "/current-week", query={"mode": self.mode})
            return data
        except BackendError as exc:
            raise UpdateFailed(str(exc)) from exc
