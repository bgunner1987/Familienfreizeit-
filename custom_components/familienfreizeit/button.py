from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError
from .client import BackendError
from .const import DOMAIN
from .entity import FFEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([RefreshButton(hass.data[DOMAIN][entry.entry_id])])


class RefreshButton(FFEntity, ButtonEntity):
    _attr_name = "Neu prüfen"
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator):
        super().__init__(coordinator, "refresh")

    async def async_press(self):
        if self._context and self._context.user_id:
            user = await self.hass.auth.async_get_user(self._context.user_id)
            if not user or not user.is_admin:
                raise HomeAssistantError("Adminrechte erforderlich")
        try:
            await self.coordinator.client.request("POST", "/refresh", {"kind": "manual"})
            await self.coordinator.async_request_refresh()
        except BackendError as exc:
            raise HomeAssistantError(str(exc)) from exc
