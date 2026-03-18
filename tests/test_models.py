"""Tests for models and geo utilities."""
import pytest
from datetime import datetime, timezone

from red_alert_il.models import Alert, AlertEvent, AlertType, City
from red_alert_il.geo import haversine_km, cities_within_radius


def _now():
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Model tests
# ---------------------------------------------------------------------------

class TestCity:
    def test_display_name_prefers_english(self):
        city = City(name_he="פתח תקווה", name_en="Petah Tikva")
        assert city.display_name == "Petah Tikva"

    def test_display_name_falls_back_to_hebrew(self):
        city = City(name_he="פתח תקווה")
        assert city.display_name == "פתח תקווה"

    def test_has_coordinates(self):
        city = City(name_he="X", lat=32.0, lon=34.0)
        assert city.has_coordinates

    def test_no_coordinates(self):
        city = City(name_he="X")
        assert not city.has_coordinates


class TestAlert:
    def _make_alert(self, cities_he=None, cities=None):
        return Alert(
            id="123",
            type=AlertType.missiles,
            cities_he=cities_he or [],
            cities=cities or [],
            received_at=_now(),
        )

    def test_cities_en(self):
        cities = [City(name_he="תל אביב", name_en="Tel Aviv"), City(name_he="חיפה")]
        alert = self._make_alert(cities=cities, cities_he=["תל אביב", "חיפה"])
        assert alert.cities_en == ["Tel Aviv"]

    def test_is_drill(self):
        alert = Alert(id="1", type=AlertType.missiles_drill, received_at=_now())
        assert alert.is_drill

    def test_not_drill(self):
        alert = Alert(id="1", type=AlertType.missiles, received_at=_now())
        assert not alert.is_drill


class TestAlertEvent:
    def test_duration(self):
        from datetime import timedelta
        start = _now()
        end = start + timedelta(seconds=90)
        alert = Alert(id="1", type=AlertType.missiles, received_at=start)
        event = AlertEvent(alert=alert, started_at=start, ended_at=end)
        assert event.duration_seconds == pytest.approx(90.0)

    def test_added_and_removed_cities(self):
        alert = Alert(
            id="1", type=AlertType.missiles,
            cities_he=["תל אביב", "חיפה"],
            received_at=_now(),
        )
        event = AlertEvent(
            alert=alert,
            started_at=_now(),
            previous_cities_he=["תל אביב", "ירושלים"],
        )
        assert "חיפה" in event.added_cities
        assert "ירושלים" in event.removed_cities
        assert "תל אביב" not in event.added_cities


# ---------------------------------------------------------------------------
# Geo tests
# ---------------------------------------------------------------------------

class TestHaversine:
    def test_same_point_is_zero(self):
        assert haversine_km(32.0, 34.0, 32.0, 34.0) == pytest.approx(0.0)

    def test_known_distance(self):
        # Tel Aviv to Jerusalem is roughly 54 km
        dist = haversine_km(32.0853, 34.7818, 31.7683, 35.2137)
        assert 50 < dist < 60

    def test_cities_within_radius(self):
        store_data = {
            "פתח תקווה": {"lat": 32.084, "lon": 34.888, "areaname": "גוש דן"},
            "אילת":      {"lat": 29.557, "lon": 34.952, "areaname": "ערבה"},
        }
        # Petah Tikva coords, 10 km radius — should match Petah Tikva, not Eilat
        matches = cities_within_radius(32.084, 34.888, 10, store_data)
        assert "פתח תקווה" in matches
        assert "אילת" not in matches
