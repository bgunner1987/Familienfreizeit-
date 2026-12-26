"""Read polling and optional locally forwarded HA home/weather context."""

from datetime import datetime, timedelta
import logging
from typing import Any, override

from awesomeversion import AwesomeVersion

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)
from homeassistant.util import dt as dt_util

from .client import BackendError, BackendUnreachable, Client
from .const import (
    CONF_HOME_ZONE,
    CONF_MODE,
    CONF_WEATHER,
    DEFAULT_HOME_ZONE,
    DEFAULT_MODE,
    DOMAIN,
    MIN_BACKEND_VERSION,
)

_LOGGER = logging.getLogger(__name__)

CONTEXT_INTERVAL = timedelta(hours=6)
FORECAST_FIELDS = {
    "datetime",
    "condition",
    "temperature",
    "templow",
    "precipitation_probability",
}

FamilienfreizeitConfigEntry = ConfigEntry["Coordinator"]


class Coordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll the status and the suggestions of the current weekend."""

    config_entry: FamilienfreizeitConfigEntry

    def __init__(
        self, hass: HomeAssistant, client: Client, entry: FamilienfreizeitConfigEntry
    ) -> None:
        """Start with the family mode from the options."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=2),
        )
        self.client = client
        self.mode: str = entry.options.get(CONF_MODE, DEFAULT_MODE)
        self.context_at: datetime | None = None
        self._weather_missing = False

    def _weather_available(self) -> bool:
        """Return if the configured weather entity can be asked for a forecast."""
        state = self.hass.states.get(self.config_entry.options.get(CONF_WEATHER) or "")
        return state is not None and state.state != STATE_UNAVAILABLE

    def _context_due(self) -> bool:
        """Return if the home and weather context has to be sent."""
        if (
            self.context_at is None
            or dt_util.utcnow() - self.context_at > CONTEXT_INTERVAL
        ):
            return True
        # After a restart the weather entity often shows up later than this entry.
        return self._weather_missing and self._weather_available()

    async def async_send_context(self) -> None:
        """Send the home zone and the daily forecast to the backend."""
        options = self.config_entry.options
        zone = self.hass.states.get(options.get(CONF_HOME_ZONE, DEFAULT_HOME_ZONE))
        payload: dict[str, Any] = {}
        if (
            zone
            and zone.attributes.get("latitude") is not None
            and zone.attributes.get("longitude") is not None
        ):
            payload.update(
                {
                    "home_lat": zone.attributes["latitude"],
                    "home_lon": zone.attributes["longitude"],
                    "home_label": "HA-Heimzone (lokal)",
                }
            )
        weather: str = options.get(CONF_WEATHER) or ""
        self._weather_missing = bool(weather) and not self._weather_available()
        if not weather:
            # The backend keeps the last forecast until it gets a new one, so an
            # entity that was removed from the options would count for 36 more hours.
            payload.update({"weather": [], "weather_source": ""})
        elif not self._weather_missing:
            payload.update(await self._async_forecast(weather))
        if payload:
            try:
                await self.client.request("PUT", "/context", payload)
            except BackendError as err:
                if err.is_auth_error or isinstance(err, BackendUnreachable):
                    raise
                # The context is optional; without it the backend uses the last one.
                _LOGGER.warning(
                    "The backend refused the home and weather context: %s", err
                )
        self.context_at = dt_util.utcnow()

    async def _async_forecast(self, weather: str) -> dict[str, Any]:
        """Return the daily forecast as context, empty if there is none."""
        try:
            forecast: Any = await self.hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": weather, "type": "daily"},
                blocking=True,
                return_response=True,
            )
            values = [
                {k: v for k, v in day.items() if k in FORECAST_FIELDS}
                for day in forecast[weather]["forecast"][:14]
            ]
        # The forecast is optional, and any integration can be behind the entity:
        # none of its errors may take down the suggestions.
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("No optional forecast from %s: %s", weather, err)
            return {}
        return {
            "weather": values,
            "weather_source": weather,
            "weather_updated": dt_util.utcnow().isoformat(),
        }

    async def async_command(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Send a request for a user action, and show the user why it failed."""
        try:
            return await self.client.request(method, path, body)
        except BackendError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="backend_error",
                translation_placeholders={"error": str(err)},
            ) from err

    async def async_start_refresh(self) -> None:
        """Let the backend read all sources again."""
        await self.async_command("POST", "/refresh", {"kind": "manual"})
        await self.async_request_refresh()

    @callback
    def _async_check_version(self, version: str | None) -> None:
        """Keep the device up to date, and ask for an update of an old backend."""
        issue_id = f"outdated_backend_{self.config_entry.entry_id}"
        if version and AwesomeVersion(version) < MIN_BACKEND_VERSION:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                config_entry_id=self.config_entry.entry_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="outdated_backend",
                translation_placeholders={
                    "version": version,
                    "minimum": MIN_BACKEND_VERSION,
                },
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        registry = dr.async_get(self.hass)
        entry_id = self.config_entry.entry_id
        device = registry.async_get_device_by_identifier((DOMAIN, entry_id), entry_id)
        if device and device.sw_version != version:
            registry.async_update_device(device.id, sw_version=version)

    @override
    async def _async_update_data(self) -> dict[str, Any]:
        """Read the status and the suggestions for the selected family mode."""
        try:
            if self._context_due():
                await self.async_send_context()
            data = await self.client.request("GET", "/status")
            data["week"] = await self.client.request(
                "GET", "/current-week", query={"mode": self.mode}
            )
        except BackendUnreachable as err:
            raise UpdateFailedUnreachable(
                translation_domain=DOMAIN, translation_key="backend_unreachable"
            ) from err
        except BackendError as err:
            if err.is_auth_error:
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN, translation_key="invalid_auth"
                ) from err
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="backend_error",
                translation_placeholders={"error": str(err)},
            ) from err
        self._async_check_version(data.get("version"))
        return data
