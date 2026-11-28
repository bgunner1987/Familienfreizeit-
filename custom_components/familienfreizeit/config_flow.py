"""UI configuration and options, including zone.home and optional HA weather."""

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector
import voluptuous as vol
from .client import BackendError, Client, valid_backend_url
from .const import CONF_SECRET, CONF_URL, DOMAIN


def schema(defaults=None):
    d = defaults or {}
    return vol.Schema(
        {
            vol.Required(CONF_URL, default=d.get(CONF_URL, "")): str,
            vol.Required(CONF_SECRET): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
            vol.Optional("home_zone", default=d.get("home_zone", "zone.home")): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="zone")
            ),
            vol.Optional("weather_entity", default=d.get("weather_entity", "")): str,
            vol.Optional("mode", default=d.get("mode", "with_child")): vol.In(["with_child", "adults", "flexible"]),
        }
    )


class FamilienfreizeitConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input:
            try:
                user_input[CONF_URL] = valid_backend_url(user_input[CONF_URL])
                client = Client(async_get_clientsession(self.hass), user_input[CONF_URL], user_input[CONF_SECRET])
                data = await client.request("GET", "/health")
                if data.get("api_version") != 1:
                    raise ValueError("API-Version nicht unterstützt")
                await self.async_set_unique_id(data["instance_id"])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="Familienfreizeit", data=user_input)
            except BackendError as exc:
                errors["base"] = "invalid_auth" if exc.status in {401, 403} else "cannot_connect"
            except (ValueError, KeyError):
                errors["base"] = "invalid_config"
        return self.async_show_form(step_id="user", data_schema=schema(user_input), errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return FamilienfreizeitOptionsFlow()


class FamilienfreizeitOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        errors = {}
        defaults = {**self.config_entry.data, **self.config_entry.options}
        if user_input:
            try:
                # An empty secret in options keeps the existing secret.
                if not user_input.get(CONF_SECRET):
                    user_input[CONF_SECRET] = defaults[CONF_SECRET]
                user_input[CONF_URL] = valid_backend_url(user_input[CONF_URL])
                result = await Client(
                    async_get_clientsession(self.hass), user_input[CONF_URL], user_input[CONF_SECRET]
                ).request("GET", "/health")
                if result.get("api_version") != 1:
                    raise ValueError("API-Version")
                return self.async_create_entry(title="", data=user_input)
            except BackendError as exc:
                errors["base"] = "invalid_auth" if exc.status in {401, 403} else "cannot_connect"
            except ValueError:
                errors["base"] = "invalid_config"
        return self.async_show_form(step_id="init", data_schema=schema(defaults), errors=errors)
