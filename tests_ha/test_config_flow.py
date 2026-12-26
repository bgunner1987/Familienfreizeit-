"""Every flow: success, every error with recovery, and duplicates."""

from typing import Any

import aiohttp
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.familienfreizeit.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import INSTANCE, OPTIONS, SECRET, URL, Backend

USER_INPUT = {"backend_url": URL, "service_secret": SECRET, **OPTIONS}


def break_backend(backend: Backend, problem: str) -> None:
    """Let the next requests fail."""
    if problem == "offline":
        backend.error = aiohttp.ClientConnectionError("SYNTHETIC")
    elif problem == "timeout":
        backend.error = TimeoutError()
    elif problem == "secret":
        backend.secrets = set()
    elif problem == "api_version":
        backend.data("GET", "/health")["api_version"] = 2
    elif problem == "no_instance":
        backend.data("GET", "/health")["instance_id"] = ""


def repair_backend(backend: Backend) -> None:
    """Undo break_backend."""
    backend.error = None
    backend.secrets = {SECRET}
    backend.data("GET", "/health").update(api_version=1, instance_id=INSTANCE)


PROBLEMS = pytest.mark.parametrize(
    ("problem", "error"),
    [
        ("offline", "cannot_connect"),
        ("timeout", "cannot_connect"),
        ("secret", "invalid_auth"),
        ("api_version", "invalid_config"),
        ("no_instance", "invalid_config"),
    ],
)


async def start_user_flow(hass: HomeAssistant) -> dict[str, Any]:
    """Open the form to add a backend."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}
    return result


async def test_user(hass: HomeAssistant, backend: Backend) -> None:
    """The connection goes to the data, everything optional to the options."""
    result = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            **USER_INPUT,
            # Copied from a terminal, with a trailing slash and white space.
            "backend_url": URL + "/",
            "service_secret": f" {SECRET}\n",
            "weather_entity": "weather.home",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Familienfreizeit"
    assert result["data"] == {"backend_url": URL, "service_secret": SECRET}
    assert result["options"] == {**OPTIONS, "weather_entity": "weather.home"}
    assert result["result"].unique_id == INSTANCE
    assert result["result"].minor_version == 2
    await hass.async_block_till_done()
    assert result["result"].state is ConfigEntryState.LOADED


@PROBLEMS
async def test_user_error_and_recovery(
    hass: HomeAssistant, backend: Backend, problem: str, error: str
) -> None:
    """The form shows the error, and works after the cause is gone."""
    break_backend(backend, problem)
    result = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    repair_backend(backend)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == INSTANCE


@pytest.mark.parametrize(
    "url",
    [
        "http://pi.local:8766",
        "http://93.184.216.34:8766",
        "ftp://192.168.1.20",
        "http://192.168.1.20:port",
        "http://user:pw@192.168.1.20",
        "192.168.1.20",
    ],
)
async def test_user_refuses_other_urls(
    hass: HomeAssistant, backend: Backend, url: str
) -> None:
    """The secret is only ever sent to an address in the own network."""
    result = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, "backend_url": url}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"backend_url": "invalid_url"}
    assert backend.calls == []

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == INSTANCE


async def test_user_duplicate(
    hass: HomeAssistant, entry: MockConfigEntry, backend: Backend
) -> None:
    """The same backend can't be added twice, also not with another address."""
    result = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, "backend_url": "http://192.168.1.21:8766"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data["backend_url"] == URL


async def test_reconfigure(
    hass: HomeAssistant, loaded: MockConfigEntry, backend: Backend
) -> None:
    """A new address keeps the secret and the options."""
    result = await loaded.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"backend_url": "http://192.168.1.21:8766"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert loaded.data == {
        "backend_url": "http://192.168.1.21:8766",
        "service_secret": SECRET,
    }
    assert loaded.options == OPTIONS
    assert loaded.unique_id == INSTANCE
    assert loaded.state is ConfigEntryState.LOADED
    assert backend.calls[-1][4].startswith("http://192.168.1.21:8766/")


@PROBLEMS
async def test_reconfigure_error_and_recovery(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    backend: Backend,
    problem: str,
    error: str,
) -> None:
    """A connection that does not work is not saved."""
    result = await loaded.start_reconfigure_flow(hass)
    break_backend(backend, problem)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"backend_url": "http://192.168.1.21:8766"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    assert loaded.data["backend_url"] == URL

    repair_backend(backend)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"backend_url": "http://192.168.1.21:8766"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert loaded.data["backend_url"] == "http://192.168.1.21:8766"


async def test_reconfigure_new_installation(
    hass: HomeAssistant, loaded: MockConfigEntry, backend: Backend
) -> None:
    """A newly installed Pi takes over the entry, so the entities stay."""
    backend.data("GET", "/health")["instance_id"] = "new-instance"
    backend.secrets = {"new-secret"}
    result = await loaded.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"backend_url": URL, "service_secret": "new-secret"}
    )
    assert result["reason"] == "reconfigure_successful"
    assert loaded.unique_id == "new-instance"
    assert loaded.data["service_secret"] == "new-secret"


async def test_reconfigure_backend_of_other_entry(
    hass: HomeAssistant, loaded: MockConfigEntry, backend: Backend
) -> None:
    """Two entries never share a backend."""
    MockConfigEntry(domain=DOMAIN, unique_id="other").add_to_hass(hass)
    backend.data("GET", "/health")["instance_id"] = "other"
    result = await loaded.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"backend_url": "http://192.168.1.21:8766"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert loaded.data["backend_url"] == URL
    assert loaded.unique_id == INSTANCE


async def test_reauth(
    hass: HomeAssistant, entry: MockConfigEntry, backend: Backend
) -> None:
    """A refused secret asks for the new one, and then everything works again."""
    backend.secrets = {"new-secret"}
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["step_id"] == "reauth_confirm"
    assert flow["context"]["source"] == "reauth"

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"service_secret": "still-wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"service_secret": "new-secret"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.data == {"backend_url": URL, "service_secret": "new-secret"}
    assert entry.state is ConfigEntryState.LOADED


@PROBLEMS
async def test_reauth_error_and_recovery(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    backend: Backend,
    problem: str,
    error: str,
) -> None:
    """Reauthentication shows the same errors as the setup."""
    result = await loaded.start_reauth_flow(hass)
    break_backend(backend, problem)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"service_secret": SECRET}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    repair_backend(backend)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"service_secret": SECRET}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"


async def test_options(
    hass: HomeAssistant, loaded: MockConfigEntry, backend: Backend
) -> None:
    """Options are saved and used at once; a cleared weather entity stays cleared."""
    hass.config_entries.async_update_entry(
        loaded, options={**OPTIONS, "weather_entity": "weather.home"}
    )
    result = await hass.config_entries.options.async_init(loaded.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    suggested = {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description
    }
    assert suggested == {**OPTIONS, "weather_entity": "weather.home"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"home_zone": "zone.work", "mode": "adults"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert loaded.options == {"home_zone": "zone.work", "mode": "adults"}
    assert loaded.data == {"backend_url": URL, "service_secret": SECRET}
    assert loaded.state is ConfigEntryState.LOADED
    assert backend.calls[-1][2] == {"mode": "adults"}
    # The backend would use the last forecast for another 36 hours otherwise.
    context = backend.called("PUT", "/context")[-1]
    assert (context["weather"], context["weather_source"]) == ([], "")
