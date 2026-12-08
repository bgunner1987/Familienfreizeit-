import json
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Berlin")


@dataclass
class Settings:
    output_root: Path
    max_pages: int = 8
    max_total_pages: int = 40
    max_seconds: int = 600
    per_source_seconds: int = 150
    # Pages per requested calendar range (Saturday and Sunday are requested separately).
    calendar_pages: int = 6
    request_timeout: int = 15
    dns_timeout: int = 8
    max_bytes: int = 2_000_000
    domain_delay: float = 2.0
    days: int = 90
    user_agent: str = "Familienfreizeit-Netztest/0.3.0 (manual private source evaluation)"


def load_sources(path):
    raw = json.loads(path.read_text())
    if not isinstance(raw, list) or not 1 <= len(raw) <= 20:
        raise ValueError("Quellenliste muss 1–20 Einträge enthalten")
    ids = set()
    from ff_core.models import public_url

    for entry in raw:
        if set(entry) - {"id", "title", "url", "note", "calendar_urls"} or not all(
            isinstance(entry.get(k), str) and entry[k] for k in ("id", "title", "url")
        ):
            raise ValueError("Ungültiger Quelleneintrag")
        if entry["id"] in ids:
            raise ValueError("Quellen-ID doppelt")
        if len(entry["id"]) > 50 or not all(c.isalnum() or c in "-_" for c in entry["id"]):
            raise ValueError("Ungültige Quellen-ID")
        ids.add(entry["id"])
        public_url(entry["url"])
        calendars = entry.get("calendar_urls", [])
        if not isinstance(calendars, list) or len(calendars) > 4:
            raise ValueError("Maximal vier ausdrücklich freigegebene Kalender-URLs je Quelle")
        for url in calendars:
            if not isinstance(url, str):
                raise ValueError("Kalender-URL muss Text sein")
            public_url(url)
    return raw
