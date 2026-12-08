"""Bounded, DNS-pinned public HTTP for the standalone manual source probe.
No environment proxy, no credentials, no LAN/metadata URLs, no browser bypass.
"""

import asyncio
import email.utils
import hashlib
import ipaddress
import random
import socket
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import aiohttp
from aiohttp.abc import AbstractResolver

from .models import public_url


class SourceError(Exception):
    def __init__(self, code, message=None, http_status=None):
        self.code = code
        self.http_status = http_status
        super().__init__(message or code)


class UnsafeURL(SourceError):
    pass


def global_ip(address):
    try:
        ip = ipaddress.ip_address(address)
        if isinstance(ip, ipaddress.IPv6Address):
            if ip.ipv4_mapped:
                return global_ip(str(ip.ipv4_mapped))
            if ip.sixtofour:
                return global_ip(str(ip.sixtofour))
            if ip in ipaddress.IPv6Network("64:ff9b::/96"):
                return global_ip(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))
        return ip.is_global and not ip.is_multicast and not ip.is_reserved
    except ValueError:
        return False


async def validate_url(url, resolve=None, timeout=8):
    try:
        public_url(url)
        host = urlsplit(url).hostname
    except (ValueError, TypeError) as exc:
        raise UnsafeURL(
            "unsafe_url",
            "Nur öffentliche HTTP(S)-URLs ohne Zugangsdaten auf Port 80/443",
        ) from exc
    if (
        not host
        or host.rstrip(".").lower() == "localhost"
        or host.rstrip(".").lower().endswith((".local", ".localhost", ".internal"))
    ):
        raise UnsafeURL("unsafe_host", "Lokale/Metadaten-Quelladresse gesperrt")
    resolver = resolve or asyncio.get_running_loop().getaddrinfo
    try:
        addresses = await asyncio.wait_for(
            resolver(
                host,
                urlsplit(url).port or (443 if url.startswith("https:") else 80),
                type=socket.SOCK_STREAM,
            ),
            timeout=timeout,
        )
    except TimeoutError as exc:
        raise SourceError("dns_timeout", "Zeitlimit bei der DNS-Auflösung") from exc
    except OSError as exc:
        raise SourceError(
            "dns_error",
            "DNS-Auflösung fehlgeschlagen; Internet/DNS auf diesem Rechner prüfen",
        ) from exc
    ips = sorted({str(a[4][0]) for a in addresses})
    if not ips or any(not global_ip(ip) for ip in ips):
        raise UnsafeURL("private_address", "Private, lokale oder gemischte DNS-Ziele gesperrt")
    return ips


class PinnedResolver(AbstractResolver):
    def __init__(self, host, ips):
        self.host, self.ips = host, ips

    async def resolve(self, host, port=0, family=socket.AF_INET):
        if host != self.host:
            raise UnsafeURL("dns_host_mismatch", "Unerwarteter DNS-Host")
        return [
            {
                "hostname": host,
                "host": ip,
                "port": port,
                "family": socket.AF_INET6 if ":" in ip else socket.AF_INET,
                "proto": 0,
                "flags": 0,
            }
            for ip in self.ips
        ]

    async def close(self):
        pass


@dataclass
class Fetch:
    url: str
    status: int
    body: bytes
    mime: str
    etag: str = ""
    modified: str = ""
    fetched_at: str = ""

    @property
    def sha256(self):
        return hashlib.sha256(self.body).hexdigest()


def retry_seconds(value):
    try:
        return max(0, float(value))
    except (ValueError, TypeError):
        try:
            return max(
                0,
                email.utils.parsedate_to_datetime(value).timestamp() - datetime.now(UTC).timestamp(),
            )
        except (ValueError, TypeError, OverflowError):
            return 60.0


class PublicFetcher:
    ALLOWED = {
        "text/html",
        "application/xhtml+xml",
        "text/calendar",
        "application/ics",
        "text/plain",
        "application/rss+xml",
        "application/atom+xml",
        "application/xml",
        "text/xml",
        "application/json",
        "application/ld+json",
        "application/pdf",
    }

    def __init__(self, settings):
        self.settings = settings
        self.trace = []
        self.robots = {}
        self.domain_delay = {}
        self.next_allowed = {}
        self.cooldown = {}
        self.lock = asyncio.Lock()

    async def _wait_spacing(self, host):
        if self.cooldown.get(host, 0) > time.monotonic():
            raise SourceError(
                "rate_limited",
                "Anbieter verlangt Wartezeit; diese Domain wird im Test nicht weiter abgerufen",
                429,
            )
        wait = max(0, self.next_allowed.get(host, 0) - time.monotonic())
        if wait > 20:
            raise SourceError(
                "provider_delay",
                "Anbieter-Wartezeit überschreitet den kurzen Testlauf; Abruf ausgelassen",
            )
        if wait:
            await asyncio.sleep(wait)
        self.next_allowed[host] = time.monotonic() + self.domain_delay.get(host, self.settings.domain_delay)

    async def _once(self, url, phase):
        row = {
            "url": url,
            "phase": phase,
            "at": datetime.now(UTC).isoformat(),
            "http_status": None,
        }
        self.trace.append(row)
        began = time.monotonic()
        try:
            host = urlsplit(url).hostname
            await self._wait_spacing(host)
            ips = await validate_url(url, timeout=self.settings.dns_timeout)
            row["public_dns_validated"] = True
            connector = aiohttp.TCPConnector(resolver=PinnedResolver(host, ips), use_dns_cache=False, limit=1)
            async with aiohttp.ClientSession(
                connector=connector,
                trust_env=False,
                timeout=aiohttp.ClientTimeout(total=self.settings.request_timeout),
                headers={
                    "User-Agent": self.settings.user_agent,
                    "Accept": ", ".join(sorted(self.ALLOWED)),
                },
            ) as session:
                async with session.get(url, allow_redirects=False) as response:
                    row["http_status"] = response.status
                    if response.status in {301, 302, 303, 307, 308}:
                        if not response.headers.get("Location"):
                            raise SourceError(
                                "redirect_missing",
                                "Weiterleitung ohne Ziel",
                                response.status,
                            )
                        redirect = urljoin(url, response.headers["Location"])
                        row["redirect_to"] = redirect
                        return None, redirect
                    if response.status == 429:
                        seconds = retry_seconds(response.headers.get("Retry-After", "60"))
                        self.cooldown[host] = time.monotonic() + max(1, seconds)
                        row["retry_after_seconds"] = seconds
                        raise SourceError(
                            "rate_limited",
                            "HTTP 429: keine weiteren Abrufe dieser Domain vor Ablauf der Anbieter-Wartezeit",
                            429,
                        )
                    if response.status != 200:
                        raise SourceError("http_error", f"HTTP {response.status}", response.status)
                    mime = response.content_type.lower()
                    row["mime"] = mime
                    if mime not in self.ALLOWED:
                        raise SourceError("mime_unsupported", "Nicht unterstützter MIME-Typ: " + mime)
                    if response.content_length and response.content_length > self.settings.max_bytes:
                        raise SourceError("too_large", "Download überschreitet das Testlimit")
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(32768):
                        body.extend(chunk)
                        if len(body) > self.settings.max_bytes:
                            raise SourceError(
                                "too_large",
                                "Entpackter Download überschreitet das Testlimit",
                            )
                    if mime == "application/pdf" and not body.startswith(b"%PDF-"):
                        raise SourceError("invalid_pdf", "PDF-Signatur fehlt")
                    row["bytes"] = len(body)
                    row["sha256"] = hashlib.sha256(body).hexdigest()
                    return Fetch(
                        url,
                        200,
                        bytes(body),
                        mime,
                        response.headers.get("ETag", ""),
                        response.headers.get("Last-Modified", ""),
                    ), None
        except SourceError as exc:
            row["error_code"] = exc.code
            raise
        except aiohttp.ClientConnectorCertificateError as exc:
            row["error_code"] = "tls_error"
            raise SourceError(
                "tls_error",
                "TLS-Zertifikat ungültig; Zertifikatsprüfung bleibt eingeschaltet",
            ) from exc
        except TimeoutError as exc:
            row["error_code"] = "http_timeout"
            raise SourceError("http_timeout", "HTTP-Zeitlimit überschritten") from exc
        except (OSError, aiohttp.ClientError) as exc:
            row["error_code"] = "connection_error"
            raise SourceError("connection_error", "Öffentliche HTTP-Verbindung fehlgeschlagen") from exc
        finally:
            row["elapsed_seconds"] = round(time.monotonic() - began, 3)

    async def _robots_allowed(self, url):
        p = urlsplit(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in self.robots:
            try:
                current = origin + "/robots.txt"
                response = None
                for _ in range(5):
                    response, redirect = await self._once(current, "robots")
                    if not redirect:
                        break
                    current = redirect
                if response is None:
                    raise SourceError("robots_redirect_limit", "robots.txt: zu viele Weiterleitungen")
                text = response.body.decode("utf-8-sig", "replace")
                if "<html" in text[:2000].lower() or "<!doctype html" in text[:2000].lower():
                    raise SourceError(
                        "robots_unreadable",
                        "robots.txt lieferte HTML statt einer überprüfbaren Regeldatei",
                    )
                rp = RobotFileParser()
                rp.parse(text.splitlines())
            except SourceError as exc:
                if exc.http_status in {404, 410}:
                    rp = RobotFileParser()
                    rp.parse(["User-agent: *", "Allow: /"])
                else:
                    raise SourceError(
                        "robots_unavailable",
                        "robots.txt nicht sicher prüfbar: " + str(exc),
                        exc.http_status,
                    ) from exc
            self.robots[origin] = rp
        rp = self.robots[origin]
        if not rp.can_fetch(self.settings.user_agent, url):
            raise SourceError("robots_disallowed", "robots.txt untersagt den Abruf dieser URL")
        delay = max(
            self.settings.domain_delay,
            float(rp.crawl_delay(self.settings.user_agent) or 0),
        )
        rate = rp.request_rate(self.settings.user_agent)
        if rate and rate.requests:
            delay = max(delay, rate.seconds / rate.requests)
        if delay > 20:
            raise SourceError(
                "provider_delay",
                "robots.txt fordert mehr als 20 Sekunden Abstand; dieser kurze Test lässt die Quelle aus",
            )
        host = p.hostname
        self.domain_delay[host] = delay
        # Honor a newly discovered crawl delay after the robots request too.
        self.next_allowed[host] = max(self.next_allowed.get(host, 0), time.monotonic() + delay)

    async def fetch(self, url):
        from ff_select.social import is_social_host

        if is_social_host(urlsplit(url).hostname):
            raise SourceError(
                "social_hint_only",
                "Social-Media-Link nur als Hinweis verwendbar: ohne autorisierten Plattformzugriff kein automatischer Import; Link/Text separat übergeben",
            )
        async with self.lock:
            current = url
            for _ in range(6):
                if is_social_host(urlsplit(current).hostname):
                    raise SourceError("social_hint_only", "Weiterleitung zu Social Media wird nicht automatisch ausgelesen")
                await validate_url(current, timeout=self.settings.dns_timeout)
                await self._robots_allowed(current)
                for attempt in range(2):
                    try:
                        result, redirect = await self._once(current, "content")
                        break
                    except SourceError as exc:
                        transient = (
                            exc.code in {"http_timeout", "connection_error"}
                            or exc.http_status is not None
                            and 500 <= exc.http_status < 600
                        )
                        if not transient or attempt == 1:
                            raise
                        await asyncio.sleep(1 + random.random())
                if not redirect:
                    return result
                current = redirect
            raise SourceError("redirect_limit", "Zu viele HTTP-Weiterleitungen")
