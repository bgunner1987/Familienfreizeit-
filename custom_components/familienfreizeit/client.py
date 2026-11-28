"""HA-owned LAN client, role-specific bearer tokens; never exposed to the card."""

import asyncio
import ipaddress
import hashlib
import hmac
from urllib.parse import urlencode, urlsplit
import aiohttp


class BackendError(Exception):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


def valid_backend_url(url):
    p = urlsplit(url)
    if p.scheme not in {"http", "https"} or not p.hostname or p.username or p.password or p.query or p.fragment:
        raise ValueError("Ungültige Backend-URL")
    try:
        address = ipaddress.ip_address(p.hostname)
    except ValueError:
        raise ValueError("Bitte die geprüfte lokale IP-Adresse des Pi verwenden") from None
    networks = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"] if address.version == 4 else ["fc00::/7"]
    if not address.is_loopback and not any(address in ipaddress.ip_network(n) for n in networks):
        raise ValueError("Backend muss eine lokale LAN-Adresse sein")
    return url.rstrip("/")


class Client:
    def __init__(self, session, url, secret):
        self.session, self.url, self.secret = session, valid_backend_url(url), secret

    async def request(self, method, path, body=None, query=None, admin=True):
        token = (
            self.secret
            if admin
            else hmac.new(self.secret.encode(), b"familienfreizeit-feedback-v1", hashlib.sha256).hexdigest()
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
                    if len(raw) + len(chunk) > 2_000_000:
                        raise BackendError("Backend-Antwort zu groß")
                    raw.extend(chunk)
                import json

                try:
                    data = json.loads(raw)
                except ValueError as exc:
                    raise BackendError("Backend lieferte ungültiges JSON", response.status) from exc
                if response.status >= 300:
                    raise BackendError(
                        str(data.get("message", "Backend-Anfrage fehlgeschlagen"))[:250], response.status
                    )
                return data
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise BackendError("Pi-Backend nicht erreichbar; letzter Datenstand bleibt verfügbar") from exc
