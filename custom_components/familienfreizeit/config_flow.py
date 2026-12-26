"""UI configuration and options, including zone.home and optional HA weather."""

from collections.abc import Mapping
from typing import Any, override

import probatio

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import BackendError, Client
from .const import (
    CONF_HOME_ZONE,
    CONF_MODE,
    CONF_SECRET,
    CONF_URL,
    CONF_WEATHER,
    DEFAULT_HOME_ZONE,
    DEFAULT_MODE,
    DOMAIN,
)
from .coordinator import FamilienfreizeitConfigEntry

URL_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
)
SECRET_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)
OPTIONS_SCHEMA = probatio.Schema(
    {
        probatio.Required(
            CONF_HOME_ZONE, default=DEFAULT_HOME_ZONE
        ): selector.EntitySelector(selector.EntitySelectorConfig(domain="zone")),
        probatio.Optional(CONF_WEATHER): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="weather")
        ),
        probatio.Required(CONF_MODE, default=DEFAULT_MODE): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=["with_child", "adults", "flexible"], translation_key="mode"
            )
        ),
    }
)
USER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_URL): URL_SELECTOR,
        probatio.Required(CONF_SECRET): SECRET_SELECTOR,
    }
).extend(OPTIONS_SCHEMA.schema)
RECONFIGURE_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_URL): URL_SELECTOR,
        probatio.Optional(CONF_SECRET): SECRET_SELECTOR,
    }
)
REAUTH_SCHEMA = probatio.Schema({probatio.Required(CONF_SECRET): SECRET_SELECTOR})


class FamilienfreizeitConfigFlow(ConfigFlow, domain=DOMAIN):
    """Connect to a backend; the entry belongs to the instance ID of its database."""

    VERSION = 1
    MINOR_VERSION = 2

    async def _async_connect(
        self, url: str, secret: str, errors: dict[str, str]
    ) -> dict[str, str] | None:
        """Return the tested connection and set the unique ID, or fill the errors."""
        try:
            client = Client(async_get_clientsession(self.hass), url, secret.strip())
        except ValueError:
            errors[CONF_URL] = "invalid_url"
            return None
        try:
            health = await client.request("GET", "/health")
        except BackendError as exc:
            errors["base"] = "invalid_auth" if exc.is_auth_error else "cannot_connect"
            return None
        if health.get("api_version") != 1 or not health.get("instance_id"):
            errors["base"] = "invalid_config"
            return None
        await self.async_set_unique_id(health["instance_id"], raise_on_progress=False)
        return {CONF_URL: client.url, CONF_SECRET: client.secret}

    @callback
    def _async_finish_update(
        self, entry: FamilienfreizeitConfigEntry, connection: dict[str, str]
    ) -> ConfigFlowResult:
        """Save a tested connection in the existing entry.

        A newly installed Pi has a new secret and a new instance ID. It may take over
        the entry, so the entities and their history survive the new installation.
        """
        if entry.unique_id != self.unique_id:
            self._abort_if_unique_id_configured()
        return self.async_update_reload_and_abort(
            entry, unique_id=self.unique_id, data_updates=connection
        )

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the connection and the options, and test the connection."""
        errors: dict[str, str] = {}
        if user_input is not None:
            connection = await self._async_connect(
                user_input[CONF_URL], user_input[CONF_SECRET], errors
            )
            if connection:
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Familienfreizeit",
                    data=connection,
                    options={
                        key: value
                        for key, value in user_input.items()
                        if key not in connection
                    },
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address or the secret; an empty secret keeps the old one."""
        errors: dict[str, str] = {}
        entry: FamilienfreizeitConfigEntry = self._get_reconfigure_entry()
        if user_input is not None:
            connection = await self._async_connect(
                user_input[CONF_URL],
                user_input.get(CONF_SECRET) or entry.data[CONF_SECRET],
                errors,
            )
            if connection:
                return self._async_finish_update(entry, connection)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                RECONFIGURE_SCHEMA, user_input or {CONF_URL: entry.data[CONF_URL]}
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start after the backend refused the secret."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new secret."""
        errors: dict[str, str] = {}
        entry: FamilienfreizeitConfigEntry = self._get_reauth_entry()
        if user_input is not None:
            connection = await self._async_connect(
                entry.data[CONF_URL], user_input[CONF_SECRET], errors
            )
            if connection:
                return self._async_finish_update(entry, connection)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            description_placeholders={"url": entry.data[CONF_URL]},
            errors=errors,
        )

    @staticmethod
    @callback
    @override
    def async_get_options_flow(
        config_entry: FamilienfreizeitConfigEntry,
    ) -> FamilienfreizeitOptionsFlow:
        """Return the options flow."""
        return FamilienfreizeitOptionsFlow()


class FamilienfreizeitOptionsFlow(OptionsFlowWithReload):
    """Change what is sent to the backend; the connection is not part of this."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and save the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, self.config_entry.options
            ),
        )
