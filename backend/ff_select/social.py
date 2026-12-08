"""Private social hints are user supplied. No scraping/login or paid platform API."""

import hashlib
from datetime import datetime, UTC
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator
from ff_core.models import public_url

SOCIAL_HOSTS = {
    "facebook.com",
    "www.facebook.com",
    "m.facebook.com",
    "fb.com",
    "www.instagram.com",
    "instagram.com",
    "x.com",
    "www.x.com",
    "twitter.com",
    "www.twitter.com",
    "tiktok.com",
    "www.tiktok.com",
}


def is_social_host(host):
    return bool(host) and any(
        host == base or host.endswith("." + base)
        for base in ["facebook.com", "fb.com", "instagram.com", "x.com", "twitter.com", "tiktok.com"]
    )


def platform(url):
    host = urlsplit(url).hostname or ""
    if is_social_host(host):
        return (
            "Instagram"
            if "instagram" in host
            else "Facebook"
            if "facebook" in host or host.endswith("fb.com")
            else "X"
            if host in {"x.com", "www.x.com", "twitter.com", "www.twitter.com"}
            else "TikTok"
        )
    return "Öffentliche Website"


class Hint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str
    title: str = Field(default="", max_length=300)
    text: str = Field(default="", max_length=4000)
    # Never silently turn a social post or quoted poster into a verified event.
    status: str = "user_supplied_unverified"
    share: bool = False
    _url = field_validator("url")(public_url)

    @field_validator("status")
    @classmethod
    def unverified_only(cls, value):
        if value != "user_supplied_unverified":
            raise ValueError("Hinweise werden erst nach separater Quellenprüfung als Termine übernommen")
        return value


def add_hint(store, hint):
    data = hint.model_dump()
    data.update(
        platform=platform(hint.url),
        created_at=datetime.now(UTC).isoformat(),
        note="Unbestätigter Hinweis; keine bestätigte Veranstaltung und keine automatische Teilnahmeempfehlung",
    )
    ident = hashlib.sha256((hint.url + "|" + hint.title).encode()).hexdigest()[:24]
    import json

    with store.db:
        store.db.execute(
            "INSERT INTO hints VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
            (ident, json.dumps(data, ensure_ascii=False), data["created_at"]),
        )
    return ident


def read_hints(store):
    import json

    return [
        dict(json.loads(row["data"]), id=row["id"])
        for row in store.db.execute("SELECT * FROM hints ORDER BY created_at DESC")
    ]
