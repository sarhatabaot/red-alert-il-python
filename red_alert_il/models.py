"""
red_alert_il.models
-------------------
Pydantic v2 models representing alerts and related data.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Alert type enum
# ---------------------------------------------------------------------------

class AlertType(str, Enum):
    missiles                      = "missiles"
    missiles_drill                = "missilesDrill"
    radiological_event            = "radiologicalEvent"
    radiological_event_drill      = "radiologicalEventDrill"
    earthquake                    = "earthQuake"
    earthquake_drill              = "earthQuakeDrill"
    tsunami                       = "tsunami"
    tsunami_drill                 = "tsunamiDrill"
    hostile_aircraft_intrusion    = "hostileAircraftIntrusion"
    hostile_aircraft_intrusion_drill = "hostileAircraftIntrusionDrill"
    hazardous_materials           = "hazardousMaterials"
    hazardous_materials_drill     = "hazardousMaterialsDrill"
    terrorist_infiltration        = "terroristInfiltration"
    terrorist_infiltration_drill  = "terroristInfiltrationDrill"
    news_flash                    = "newsFlash"
    unknown                       = "unknown"
    none                          = "none"


# Mapping from the numeric category in the API response to AlertType
CATEGORY_TO_TYPE: dict[int, AlertType] = {
    1:   AlertType.missiles,
    2:   AlertType.missiles_drill,
    3:   AlertType.radiological_event,
    4:   AlertType.radiological_event_drill,
    5:   AlertType.earthquake,
    6:   AlertType.earthquake_drill,
    7:   AlertType.tsunami,
    8:   AlertType.tsunami_drill,
    9:   AlertType.hostile_aircraft_intrusion,
    10:  AlertType.hostile_aircraft_intrusion_drill,
    11:  AlertType.hazardous_materials,
    12:  AlertType.hazardous_materials_drill,
    13:  AlertType.terrorist_infiltration,
    14:  AlertType.terrorist_infiltration_drill,
    20:  AlertType.news_flash,
    139: AlertType.unknown,
}


# ---------------------------------------------------------------------------
# City model
# ---------------------------------------------------------------------------

class City(BaseModel):
    """A city that can appear in an alert, optionally enriched with coordinates."""

    name_he: str = Field(..., description="City name in Hebrew (from the API)")
    name_en: str | None = Field(None, description="City name in English (user-supplied translation)")
    region_he: str | None = Field(None, description="Region/district in Hebrew")
    lat: float | None = Field(None, description="Latitude (from city data cache)")
    lon: float | None = Field(None, description="Longitude (from city data cache)")
    countdown: int | None = Field(None, description="Seconds to take shelter (from city data)")

    @property
    def display_name(self) -> str:
        """Returns English name if available, otherwise Hebrew."""
        return self.name_en or self.name_he

    @property
    def has_coordinates(self) -> bool:
        return self.lat is not None and self.lon is not None


# ---------------------------------------------------------------------------
# Alert model
# ---------------------------------------------------------------------------

class Alert(BaseModel):
    """A single active alert from Pikud Haoref."""

    id: str = Field(..., description="Unique alert ID from the API")
    type: AlertType = Field(..., description="Alert type")
    cities_he: list[str] = Field(default_factory=list, description="Raw Hebrew city names from the API")
    cities: list[City] = Field(default_factory=list, description="Enriched city objects")
    instructions_he: str = Field("", description="Safety instructions in Hebrew")
    received_at: datetime = Field(..., description="Timestamp when this alert was first received")

    @property
    def cities_en(self) -> list[str]:
        """English city names for cities that have a translation."""
        return [c.name_en for c in self.cities if c.name_en]

    @property
    def is_drill(self) -> bool:
        return "drill" in self.type.value.lower() or "Drill" in self.type.value

    def model_post_init(self, __context: Any) -> None:
        # Ensure cities_he is always populated from cities if not set directly
        if not self.cities_he and self.cities:
            object.__setattr__(self, "cities_he", [c.name_he for c in self.cities])


# ---------------------------------------------------------------------------
# Alert event model (emitted to subscribers)
# ---------------------------------------------------------------------------

class AlertEvent(BaseModel):
    """
    Emitted by the poller when an alert starts, updates, or ends.
    """

    alert: Alert
    started_at: datetime
    ended_at: datetime | None = None
    previous_cities_he: list[str] | None = Field(
        None,
        description="Set on alert_update events; the city list before the change",
    )

    @property
    def duration_seconds(self) -> float | None:
        if self.ended_at is None:
            return None
        return (self.ended_at - self.started_at).total_seconds()

    @property
    def added_cities(self) -> list[str]:
        """Cities added since the last update (alert_update events only)."""
        if self.previous_cities_he is None:
            return []
        prev = set(self.previous_cities_he)
        return [c for c in self.alert.cities_he if c not in prev]

    @property
    def removed_cities(self) -> list[str]:
        """Cities removed since the last update (alert_update events only)."""
        if self.previous_cities_he is None:
            return []
        curr = set(self.alert.cities_he)
        return [c for c in self.previous_cities_he if c not in curr]
