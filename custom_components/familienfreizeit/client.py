"""HA-owned LAN client, role-specific bearer tokens; never exposed to the card."""

import hashlib
import hmac
import ipaddress
import json
from typing import Any
from urllib.parse import urlencode, urlsplit

import aiohttp

MAX_RESPONSE_BYTES = 2_000_000


class BackendError(Exception):
    """The backend refused a request or answered with something unusable."""

    def __init__(self, message: str, status: int = 0) -> None:
        """Store the message for the user and the HTTP status, 0 without one."""
        super().__init__(message)
        self.status = status

    @property
    def is_auth_error(self) -> bool:
        """Return if the service secret was refused."""
        return self.status in {401, 403}


class BackendUnreachable(BackendError):
    """The Pi did not answer at all."""


def valid_backend_url(url: str) -> str:
    """Return the normalized URL, or raise ValueError if it is not a LAN address."""
    p = urlsplit(url.strip())
    if (
        p.scheme not in {"http", "https"}
        or not p.hostname
        or p.port == 0
        or p.username
        or p.password
        or p.query
        or p.fragment
    ):
        raise ValueError("Ungültige Backend-URL")
    try:
        address = ipaddress.ip_address(p.hostname)
    except ValueError:
        raise ValueError(
            "Bitte die geprüfte lokale IP-Adresse des Pi verwenden"
        ) from None
    networks = (
        ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
        if address.version == 4
        else ["fc00::/7"]
    )
    if not address.is_loopback and not any(
        address in ipaddress.ip_network(n) for n in networks
    ):
        raise ValueError("Backend muss eine lokale LAN-Adresse sein")
    return p.geturl().rstrip("/")


class Client:
    """Talk to the HTTP API of the Pi backend."""

    def __init__(self, session: aiohttp.ClientSession, url: str, secret: str) -> None:
        """Use the web session of Home Assistant."""
        self.session = session
        self.url = valid_backend_url(url)
        self.secret = secret

    async def request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        query: dict[str, Any] | None = None,
        admin: bool = True,
    ) -> dict[str, Any]:
        """Send one request and return the JSON object of the answer."""
        token = (
            self.secret
            if admin
            else hmac.new(
                self.secret.encode(), b"familienfreizeit-feedback-v1", hashlib.sha256
            ).hexdigest()
        )
        url = self.url + "/api/v1" + path
        if query:
            url += "?" + urlencode(query)
        try:
            async with self.session.request(
                method,
                url,
                json=body if method != "GET" else None,
                headers={"Authorization": "Bearer " + token},
                timeout=aiohttp.ClientTimeout(total=25),
                allow_redirects=False,
            ) as response:
                raw = bytearray()
                async for chunk in response.content.iter_chunked(32768):
                    if len(raw) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise BackendError("Backend-Antwort zu groß")
                    raw.extend(chunk)
                status = response.status
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise BackendUnreachable(
                "Pi-Backend nicht erreichbar; letzter Datenstand bleibt verfügbar"
            ) from exc
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise BackendError("Backend lieferte ungültiges JSON", status) from exc
        if not isinstance(data, dict):
            raise BackendError("Backend lieferte unerwartete Daten", status)
        if status >= 300:
            raise BackendError(
                str(data.get("message", "Backend-Anfrage fehlgeschlagen"))[:250], status
            )
        return data
