"""Validated public contract. Free-form source text is always inert data."""

import re
from datetime import date, datetime
from datetime import date as DateType
from typing import Literal
from urllib.parse import urlsplit
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Mode = Literal["with_child", "adults", "flexible"]


def public_url(value: str) -> str:
    p = urlsplit(value)
    if p.scheme not in {"http", "https"} or not p.hostname or p.username or p.password or p.port not in {None, 80, 443}:
        raise ValueError("Nur öffentliche HTTP(S)-URLs ohne Zugangsdaten auf Port 80/443")
    if len(value) > 2000 or any(c in value for c in ["\r", "\n", "\x00"]):
        raise ValueError("Ungültige URL")
    return value.split("#")[0]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class SourceIn(Strict):
    title: str = Field(min_length=2, max_length=150)
    url: str = Field(max_length=2000)
    kind: Literal["auto", "html", "ics", "rss", "jsonld", "pdf", "destination"] = "auto"
    enabled: bool = True
    interval_hours: int = Field(default=168, ge=168, le=168)
    max_pages: int = Field(default=12, ge=1, le=20)
    max_depth: int = Field(default=1, ge=0, le=1)
    search_area: str = Field(default="Bleckede und Umgebung", max_length=300)
    terms_checked: bool = False
    _url = field_validator("url")(public_url)


class Member(Strict):
    label: str = Field(max_length=40)
    birth_date: date
    role: Literal["adult", "child"]

    @field_validator("birth_date")
    @classmethod
    def plausible(cls, value):
        if not date(1900, 1, 1) <= value <= date.today():
            raise ValueError("Geburtsdatum unplausibel")
        return value


class Preferences(Strict):
    mode: Mode = "with_child"
    members: list[Member] = Field(
        default_factory=lambda: [
            # Neutral placeholders; the real dates live only in the local profile database.
            Member(label="Erwachsener 1", birth_date=date(1990, 1, 1), role="adult"),
            Member(label="Erwachsene 2", birth_date=date(1990, 1, 1), role="adult"),
            Member(label="Kind", birth_date=date(2024, 1, 1), role="child"),
        ]
    )
    adult_dates_approximate: bool = True
    interests: str = Field(default="", max_length=3000)
    adult1_interests: str = Field(default="", max_length=2000)
    adult2_interests: str = Field(default="", max_length=2000)
    exclusions: str = Field(default="", max_length=2000)
    indoor_preference: Literal["any", "indoor", "outdoor"] = "any"
    season_preference: str = Field(default="", max_length=500)
    nap_start: str = Field(default="", pattern=r"^(|[0-2][0-9]:[0-5][0-9])$")
    nap_end: str = Field(default="", pattern=r"^(|[0-2][0-9]:[0-5][0-9])$")
    home_lat: float | None = Field(default=None, ge=-90, le=90)
    home_lon: float | None = Field(default=None, ge=-180, le=180)
    home_label: str = Field(default="Bleckede (Näherungsstartpunkt)", max_length=100)
    routing_provider: Literal["osrm", "ha_waze", "osrm_then_waze"] = "osrm"
    max_minutes: int = Field(default=60, ge=10, le=60)
    highlight_minutes: int = Field(default=90, ge=60, le=90)
    # Vehicle for the trip cost: combustion (l/100 km, €/l) or electric (kWh/100 km, €/kWh).
    vehicle: Literal["combustion", "electric"] = "combustion"
    fuel_l_per_100km: float | None = Field(default=None, ge=1, le=40)
    fuel_eur_per_l: float | None = Field(default=None, ge=0.1, le=10)
    energy_kwh_per_100km: float | None = Field(default=None, ge=5, le=60)
    electricity_eur_per_kwh: float | None = Field(default=None, ge=0.01, le=3)
    food_eur: float | None = Field(default=None, ge=0, le=1000)
    cooldown_days: dict[str, int] = Field(
        default_factory=lambda: {"nature": 21, "museum": 120, "animals": 90, "swimming": 30, "play": 30, "other": 90}
    )
    # "history" = what you liked/disliked, transferred to similar offers (0.5.0: stronger).
    weights: dict[str, float] = Field(
        default_factory=lambda: {"fit": 0.30, "rarity": 0.15, "recency": 0.15, "weather": 0.10, "history": 0.30}
    )
    weather: list[dict] = Field(default_factory=list, max_length=14)
    weather_updated: datetime | None = None
    weather_source: str = Field(default="", max_length=120)
    rerank_feedback: bool = True
    special_events: dict[str, str] = Field(default_factory=dict)
    source_max_age_days: int = Field(default=7, ge=1, le=21)

    @model_validator(mode="after")
    def limits(self):
        for clock in (self.nap_start, self.nap_end):
            if clock and int(clock[:2]) > 23:
                raise ValueError("Uhrzeit muss zwischen 00:00 und 23:59 liegen")
        if (self.home_lat is None) != (self.home_lon is None):
            raise ValueError("Heimkoordinaten müssen paarweise gesetzt werden")
        if not 1 <= len(self.members) <= 12:
            raise ValueError("1–12 Familienmitglieder erforderlich")
        if sum(m.role == "adult" for m in self.members) != 2 or sum(m.role == "child" for m in self.members) != 1:
            raise ValueError(
                "Dieses Bedienpaket unterstützt zwei Erwachsene und ein Kind; Geburtsdaten sind editierbar"
            )
        if (
            set(self.weights) != {"fit", "rarity", "recency", "weather", "history"}
            or any(v < 0 or v > 1 for v in self.weights.values())
            or abs(sum(self.weights.values()) - 1) > 0.001
        ):
            raise ValueError("Rankinggewichte müssen zusammen 1 ergeben")
        if any(not 0 <= n <= 1095 for n in self.cooldown_days.values()):
            raise ValueError("Besuchspause muss zwischen 0 und 1095 Tagen liegen")
        return self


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
            any(x is not None for x in [self.adult, self.child, self.family, self.parking, self.child_free_under])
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
        if self.highlight and not self.highlight_reason:
            self.highlight = False
        return self


WINDOW = r"(?:[01][0-9]|2[0-3]):[0-5][0-9]-(?:[01][0-9]|2[0-3]):[0-5][0-9]"


def check_opening(opening):
    for key, windows in opening.items():
        if key not in {"0", "1", "2", "3", "4", "5", "6"}:
            raise ValueError("Öffnungstage: Montag 0 bis Sonntag 6")
        for window in windows:
            if not re.fullmatch(WINDOW, window) or window.split("-")[0] >= window.split("-")[1]:
                raise ValueError("Öffnungsfenster HH:MM-HH:MM am gleichen Tag erforderlich")


class OpeningSeason(Strict):
    months: list[int] = Field(min_length=1, max_length=12)
    opening: dict[str, list[str]] = Field(default_factory=dict)
    note: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def season_limits(self):
        if any(month < 1 or month > 12 for month in self.months):
            raise ValueError("Saisonmonate müssen 1–12 sein")
        check_opening(self.opening)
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
    # Optional season-specific opening (first matching season wins, else "opening").
    opening_seasons: list[OpeningSeason] = Field(default_factory=list, max_length=6)
    closed_dates: list[str] = Field(default_factory=list, max_length=60)
    opening_note: str = Field(default="Öffnungszeiten vor Besuch prüfen", max_length=500)
    venue_names: list[str] = Field(default_factory=list, max_length=6)
    # open_access: no opening hours (e.g. outdoor sight); windows are a daylight suggestion.
    access: Literal["opening_hours", "open_access"] = "opening_hours"
    cooldown_key: Literal["nature", "museum", "animals", "swimming", "play", "other"] = "other"
    tags: list[str] = Field(default_factory=list, max_length=10)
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
        check_opening(self.opening)
        for value in self.closed_dates:
            if not re.fullmatch(r"(?:\d{4}-)?\d{2}-\d{2}", value):
                raise ValueError("Schließtage als JJJJ-MM-TT oder MM-TT")
        return self


class FeedbackIn(Strict):
    kind: Literal["interest", "hidden", "blocked", "soon"]
    value: int = Field(ge=-1, le=1)
    week: DateType | None = None


class BookmarkIn(Strict):
    saved: bool


class VisitIn(Strict):
    date: date
    note: str = Field(default="", max_length=1000)
    id: str | None = Field(default=None, max_length=80)
    week: DateType | None = None


class RatingIn(Strict):
    visit_id: str
    stars: int | None = Field(default=None, ge=1, le=5)
    week: DateType | None = None


class RefreshIn(Strict):
    kind: Literal["collect", "publish", "recheck", "feedback", "manual"] = "manual"


class AIRating(Strict):
    fit: float = Field(ge=0, le=1)
    themes: list[str] = Field(max_length=8)
    rationale: str = Field(max_length=250)
    surprise: bool = False
    indoor_hint: Literal["unknown", "indoor", "outdoor", "mixed"] = "unknown"
    child_comfort: Literal["unknown", "likely_suitable", "likely_unsuitable"] = "unknown"
    novelty_hint: float = Field(default=0.5, ge=0, le=1)
