"""Local, editable family preferences; no inferred interests from a birth year."""

import math
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Origin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["zone.home", "manual_local", "bleckede_approx"] = "bleckede_approx"
    # Public town reference from the tourist information's own calendar link.
    lat: float = Field(default=53.2933058, ge=-90, le=90)
    lon: float = Field(default=10.7299955, ge=-180, le=180)

    @field_validator("lat", "lon")
    @classmethod
    def finite(cls, value):
        if not math.isfinite(value):
            raise ValueError("Koordinate muss endlich sein")
        return value

    @property
    def label(self):
        return (
            "Bleckede (öffentlicher Näherungsstartpunkt)"
            if self.source == "bleckede_approx"
            else "Zuhause (nur lokal hinterlegt)"
        )


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    child_birth: date = date(2024, 1, 1)
    adult_birth_years: list[int] = Field(default_factory=lambda: [1990, 1990], min_length=2, max_length=2)
    mode: Literal["with_child", "without_child", "flexible"] = "with_child"
    interests: str = Field(default="", max_length=3000)
    adult_interests: list[str] = Field(default_factory=lambda: ["", ""], min_length=2, max_length=2)
    exclusions: str = Field(default="", max_length=2000)
    origin: Origin = Field(default_factory=Origin)
    router_url: str = "http://127.0.0.1:5008"
    routing_enabled: bool = False
    max_minutes: int = Field(default=60, ge=1, le=60)
    highlight_minutes: int = Field(default=90, ge=60, le=90)
    # Only an explicitly designated, reasoned single event may use the exception.
    special_events: dict[str, str] = Field(default_factory=dict)
    weights: dict[str, float] = Field(
        default_factory=lambda: {
            "interests": 0.35,
            "rarity": 0.25,
            "visit_gap": 0.20,
            "season_weather": 0.10,
            "history": 0.10,
        }
    )
    cooldown_days: dict[str, int] = Field(
        default_factory=lambda: {"destination": 90, "exhibition": 60, "market": 45, "event": 30}
    )

    @model_validator(mode="after")
    def valid(self):
        expected = {"interests", "rarity", "visit_gap", "season_weather", "history"}
        if (
            set(self.weights) != expected
            or any(not math.isfinite(v) or v < 0 for v in self.weights.values())
            or sum(self.weights.values()) <= 0
        ):
            raise ValueError("Fünf endliche, nicht negative Rankinggewichte erforderlich")
        if any(not 1900 <= y <= 2100 for y in self.adult_birth_years):
            raise ValueError("Ungültiger Geburtsjahrgang")
        if any(not 0 <= d <= 1000 for d in self.cooldown_days.values()):
            raise ValueError("Besuchspause muss zwischen 0 und 1000 Tagen liegen")
        return self


def completed_years(birth, on):
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))


def child_age_label(birth, on):
    months = (on.year - birth.year) * 12 + on.month - birth.month - (on.day < birth.day)
    return f"{months // 12} Jahr(e), {months % 12} Monat(e)"
