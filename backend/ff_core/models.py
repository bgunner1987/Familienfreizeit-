from datetime import date, datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def public_url(value: str) -> str:
    p = urlsplit(value)
    if (
        p.scheme not in {"http", "https"}
        or not p.hostname
        or p.username
        or p.password
        or (p.port not in {None, 80, 443})
    ):
        raise ValueError("Nur öffentliche HTTP(S)-URLs ohne Zugangsdaten auf Port 80/443")
    if len(value) > 2000 or any(c in value for c in ["\r", "\n", "\x00"]):
        raise ValueError("Ungültige URL")
    return value.split("#")[0]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Price(Strict):
    adult: float | None = Field(default=None, ge=0, le=100000)
    child: float | None = Field(default=None, ge=0, le=100000)
    child_under: float | None = Field(default=None, ge=0, le=26)
    child_free_under: float | None = Field(default=None, ge=0, le=26)
    family: float | None = Field(default=None, ge=0, le=100000)
    family_covers: str = Field(default="", max_length=100)
    parking: float | None = Field(default=None, ge=0, le=1000)
    free: bool = False
    from_price: bool = False
    currency: Literal["EUR"] = "EUR"
    evidence: str = Field(default="", max_length=1000)
    url: str = Field(default="", max_length=2000)
    verified_at: str = Field(default="", max_length=60)

    @model_validator(mode="after")
    def proof(self):
        if (
            any(
                x is not None
                for x in [
                    self.adult,
                    self.child,
                    self.family,
                    self.parking,
                    self.child_free_under,
                ]
            )
            or self.free
        ):
            if not self.evidence or not self.url:
                raise ValueError("Preisangaben benötigen Beleg und URL")
        return self


class Event(Strict):
    title: str = Field(min_length=2, max_length=300)
    description: str = Field(default="", max_length=6000)
    url: str
    location: str = Field(min_length=2, max_length=500)
    organizer: str = Field(default="", max_length=300)
    start: datetime
    end: datetime | None = None
    all_day: bool = False
    uid: str = Field(default="", max_length=500)
    recurrence: str = Field(default="", max_length=500)
    status: Literal["scheduled", "cancelled", "postponed"] = "scheduled"
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    category: str = Field(default="other", max_length=60)
    min_age: float | None = Field(default=None, ge=0, le=100)
    max_age: float | None = Field(default=None, ge=0, le=120)
    child_suitability: Literal["unknown", "family", "adult_only"] = "unknown"
    stroller: bool | None = None
    indoor: bool | None = None
    highlight: bool = False
    highlight_reason: str = Field(default="", max_length=500)
    season_months: list[int] = Field(default_factory=list)
    price: Price = Field(default_factory=Price)
    booking: str = Field(default="", max_length=500)
    booking_deadline: date | None = None
    evidence: str = Field(min_length=5, max_length=1500)
    method: str = Field(max_length=80)
    confidence: float = Field(default=0.9, ge=0, le=1)
    synthetic: bool = False
    _url = field_validator("url")(public_url)

    @model_validator(mode="after")
    def sane(self):
        if self.start.tzinfo is None or (self.end and self.end.tzinfo is None):
            raise ValueError("Zeitzone erforderlich")
        if self.end and self.end < self.start:
            raise ValueError("Ende vor Beginn")
        if (self.lat is None) != (self.lon is None):
            raise ValueError("Koordinatenpaar erforderlich")
        if self.highlight and (not self.highlight_reason):
            self.highlight = False
        return self


class Destination(Strict):
    title: str = Field(min_length=2, max_length=300)
    url: str
    location: str = Field(min_length=2, max_length=500)
    description: str = Field(default="", max_length=6000)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    category: str = Field(default="other", max_length=60)
    season_months: list[int] = Field(default_factory=list)
    opening: dict[str, list[str]] = Field(default_factory=dict)
    opening_note: str = Field(default="Öffnungszeiten vor Besuch prüfen", max_length=500)
    child_suitability: Literal["unknown", "family", "adult_only"] = "unknown"
    min_age: float | None = Field(default=None, ge=0, le=100)
    max_age: float | None = Field(default=None, ge=0, le=120)
    stroller: bool | None = None
    indoor: bool | None = None
    price: Price = Field(default_factory=Price)
    evidence: str = Field(min_length=5, max_length=1500)
    synthetic: bool = False
    _url = field_validator("url")(public_url)

    @model_validator(mode="after")
    def destination_limits(self):
        if (self.lat is None) != (self.lon is None):
            raise ValueError("Zielkoordinaten müssen paarweise gesetzt sein")
        if any(month < 1 or month > 12 for month in self.season_months):
            raise ValueError("Saisonmonate müssen 1–12 sein")
        if any(key not in {"0", "1", "2", "3", "4", "5", "6"} for key in self.opening):
            raise ValueError("Öffnungstage: Montag 0 bis Sonntag 6")
        return self
