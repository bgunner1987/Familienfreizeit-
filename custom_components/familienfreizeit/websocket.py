"""Authenticated HA bridge with path/method allowlisting and server-side admin checks."""

import re
from typing import TYPE_CHECKING, Any

import probatio

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .client import BackendError
from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import Coordinator

PUBLIC_READ = {
    "/health",
    "/status",
    "/current-week",
    "/previous-week",
    "/recommendations",
    "/archive",
    "/history",
    "/job/status",
}
ADMIN_READ = {
    "/sources",
    "/preferences",
    "/catalog",
    "/diagnostics",
    "/routing/pending",
}


QUERY_PARAMETERS = {"mode", "week", "day", "offset", "limit", "visit_id"}


def allowed(method: str, path: str, is_admin: bool) -> bool:
    """Return if the user may send this request to the backend."""
    if method == "GET" and (
        path in PUBLIC_READ or re.fullmatch(r"/item-details/[a-f0-9]{24,64}", path)
    ):
        return True
    if method in {"PUT", "POST"} and re.fullmatch(
        r"/items/[a-f0-9]{24,64}/(bookmark|feedback|visit|rating)", path
    ):
        return (method == "POST") == path.endswith("/visit")
    if not is_admin:
        return False
    if method == "GET" and (
        path in ADMIN_READ or re.fullmatch(r"/sources/[a-f0-9]{24,64}", path)
    ):
        return True
    return bool(
        (
            method == "PUT"
            and (
                path == "/preferences"
                or re.fullmatch(r"/(sources|catalog)/[a-f0-9]{24,64}", path)
            )
        )
        or (
            method == "POST"
            and (
                path in {"/sources", "/catalog", "/refresh", "/geocodes"}
                or re.fullmatch(r"/sources/[a-f0-9]{24,64}/test", path)
            )
        )
        or (
            method == "DELETE"
            and re.fullmatch(
                r"/(sources/[a-f0-9]{24,64}|items/[a-f0-9]{24,64}/visit)", path
            )
        )
    )


@websocket_api.websocket_command(
    {
        probatio.Required("type"): "familienfreizeit/request",
        probatio.Optional("entry_id"): str,
        probatio.Required("method"): probatio.In(["GET", "POST", "PUT", "DELETE"]),
        probatio.Required("path"): str,
        probatio.Optional("body"): dict,
        probatio.Optional("query"): {str: probatio.Any(str, int)},
    }
)
@websocket_api.async_response
async def ws_request(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Forward one request of the card with the rights of its user."""
    entries = {
        entry.entry_id: entry
        for entry in hass.config_entries.async_loaded_entries(DOMAIN)
    }
    entry_id = msg.get("entry_id")
    if not entry_id and len(entries) > 1:
        connection.send_error(
            msg["id"], "entry_required", "Bitte entry_id in der Karte angeben"
        )
        return
    entry = entries.get(entry_id or next(iter(entries), ""))
    if entry is None:
        connection.send_error(
            msg["id"],
            "unavailable",
            "Familienfreizeit-Integration nicht verfügbar; ist das Pi-Backend"
            " erreichbar?",
        )
        return
    coordinator: Coordinator = entry.runtime_data
    is_admin = connection.user.is_admin
    if not allowed(msg["method"], msg["path"], is_admin):
        connection.send_error(
            msg["id"],
            "unauthorized",
            "Aktion nicht erlaubt; Quellen/Profil erfordern HA-Adminrechte",
        )
        return
    if set(msg.get("query", {})) - QUERY_PARAMETERS:
        connection.send_error(
            msg["id"], "invalid_query", "Unbekannter Abfrageparameter"
        )
        return
    try:
        result = await coordinator.client.request(
            msg["method"],
            msg["path"],
            msg.get("body"),
            msg.get("query"),
            admin=is_admin,
        )
    except BackendError as exc:
        connection.send_error(msg["id"], "backend_error", str(exc))
        return
    connection.send_result(msg["id"], result)
    if msg["method"] != "GET":
        await coordinator.async_request_refresh()
