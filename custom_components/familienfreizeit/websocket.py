"""Authenticated HA bridge with path/method allowlisting and server-side admin checks."""

import re
import voluptuous as vol
from homeassistant.components import websocket_api
from .client import BackendError
from .const import DOMAIN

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
ADMIN_READ = {"/sources", "/preferences", "/catalog", "/diagnostics", "/routing/pending"}


def allowed(method, path, is_admin):
    if method == "GET" and (path in PUBLIC_READ or re.fullmatch(r"/item-details/[a-f0-9]{24,64}", path)):
        return True
    if method in {"PUT", "POST"} and re.fullmatch(r"/items/[a-f0-9]{24,64}/(bookmark|feedback|visit|rating)", path):
        return (method == "POST") == path.endswith("/visit")
    if not is_admin:
        return False
    if method == "GET" and (path in ADMIN_READ or re.fullmatch(r"/sources/[a-f0-9]{24,64}", path)):
        return True
    return bool(
        (method == "PUT" and (path == "/preferences" or re.fullmatch(r"/(sources|catalog)/[a-f0-9]{24,64}", path)))
        or (
            method == "POST"
            and (
                path in {"/sources", "/catalog", "/refresh", "/geocodes"}
                or re.fullmatch(r"/sources/[a-f0-9]{24,64}/test", path)
            )
        )
        or (method == "DELETE" and re.fullmatch(r"/(sources/[a-f0-9]{24,64}|items/[a-f0-9]{24,64}/visit)", path))
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "familienfreizeit/request",
        vol.Optional("entry_id"): str,
        vol.Required("method"): vol.In(["GET", "POST", "PUT", "DELETE"]),
        vol.Required("path"): str,
        vol.Optional("body"): dict,
        vol.Optional("query"): dict,
    }
)
@websocket_api.async_response
async def ws_request(hass, connection, msg):
    entries = hass.data.get(DOMAIN, {})
    entry_id = msg.get("entry_id")
    if not entry_id:
        keys = [k for k, value in entries.items() if isinstance(value, CoordinatorType())]
        if len(keys) != 1:
            connection.send_error(msg["id"], "entry_required", "Bitte entry_id in der Karte angeben")
            return
        entry_id = keys[0]
    coordinator = entries.get(entry_id)
    if not coordinator or not hasattr(coordinator, "client"):
        connection.send_error(msg["id"], "unavailable", "Familienfreizeit-Integration nicht verfügbar")
        return
    is_admin = bool(connection.user and connection.user.is_admin)
    if not allowed(msg["method"], msg["path"], is_admin):
        connection.send_error(
            msg["id"], "unauthorized", "Aktion nicht erlaubt; Quellen/Profil erfordern HA-Adminrechte"
        )
        return
    if set(msg.get("query", {})) - {"mode", "week", "day", "offset", "limit", "visit_id"}:
        connection.send_error(msg["id"], "invalid_query", "Unbekannter Abfrageparameter")
        return
    try:
        result = await coordinator.client.request(
            msg["method"], msg["path"], msg.get("body"), msg.get("query"), admin=is_admin
        )
        connection.send_result(msg["id"], result)
        if msg["method"] != "GET":
            await coordinator.async_request_refresh()
    except BackendError as exc:
        connection.send_error(msg["id"], "backend_error", str(exc))


def CoordinatorType():
    from .coordinator import Coordinator

    return Coordinator
