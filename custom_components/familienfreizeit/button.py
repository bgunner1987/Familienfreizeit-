"""Button that starts a new run on the backend."""

from typing import override

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import Coordinator, FamilienfreizeitConfigEntry
from .entity import FFEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FamilienfreizeitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the button."""
    async_add_entities([RefreshButton(entry.runtime_data)])


class RefreshButton(FFEntity, ButtonEntity):
    """Read all sources again; for administrators and automations only."""

    def __init__(self, coordinator: Coordinator) -> None:
        """Set the key of the entity."""
        super().__init__(coordinator, "refresh")

    @override
    async def async_press(self) -> None:
        """Start the run, unless a user without admin rights pressed the button."""
        if self._context and self._context.user_id:
            user = await self.hass.auth.async_get_user(self._context.user_id)
            if not user or not user.is_admin:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="admin_required"
                )
        await self.coordinator.async_start_refresh()
