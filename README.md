# red-alert-il

An async Python client for the [Pikud Haoref](https://www.oref.org.il/) (Home Front Command) emergency alert API.

> **Note:** The oref.org.il API is only accessible from Israeli IP addresses.

---

## Installation

```bash
pip install red-alert-il          # core
pip install red-alert-il[rest]    # + FastAPI/WebSocket server
pip install red-alert-il[all]     # everything
```

With [uv](https://github.com/astral-sh/uv):

```bash
uv add red-alert-il
uv add red-alert-il[rest]
```

### Install From GitHub

If you want to consume the package directly from GitHub without publishing to PyPI:

```bash
pip install "git+https://github.com/<owner>/red-alert-il-python.git"
pip install "git+https://github.com/<owner>/red-alert-il-python.git#egg=red-alert-il[rest]"
```

With `uv`:

```bash
uv add "git+https://github.com/<owner>/red-alert-il-python.git"
uv add "git+https://github.com/<owner>/red-alert-il-python.git#egg=red-alert-il[rest]"
```

You can also pin it in your own `pyproject.toml` so `uv sync` installs it automatically:

```toml
[project]
dependencies = [
    "red-alert-il @ git+https://github.com/<owner>/red-alert-il-python.git",
]
```

With extras:

```toml
[project]
dependencies = [
    "red-alert-il[rest] @ git+https://github.com/<owner>/red-alert-il-python.git",
]
```

To pin to a branch, tag, or commit:

```toml
[project]
dependencies = [
    "red-alert-il @ git+https://github.com/<owner>/red-alert-il-python.git@main",
    "red-alert-il @ git+https://github.com/<owner>/red-alert-il-python.git@v0.1.0",
    "red-alert-il @ git+https://github.com/<owner>/red-alert-il-python.git@<commit-sha>",
]
```

For reproducible installs, prefer a tag or commit over a moving branch.

---

## Quick Start

### One-shot fetch

```python
import asyncio
from red_alert_il import OrefClient

async def main():
    async with OrefClient() as client:
        alerts = await client.get_alerts()
        for alert in alerts:
            print(alert.type, alert.cities_he)

asyncio.run(main())
```

### Event-driven polling

```python
import asyncio
from red_alert_il import OrefClient, AlertEvent

async def main():
    async with OrefClient() as client:

        @client.on("alert_start")
        async def on_start(event: AlertEvent):
            print(f"🚨 {event.alert.type.value}")
            print(f"   Cities: {event.alert.cities_he}")
            print(f"   Instructions: {event.alert.instructions_he}")

        @client.on("alert_end")
        async def on_end(event: AlertEvent):
            print(f"✅ Alert over. Duration: {event.duration_seconds:.0f}s")

        @client.on("alert_update")
        async def on_update(event: AlertEvent):
            print(f"⚡ Alert escalated. Added: {event.added_cities}")

        @client.on("error")
        async def on_error(exc: Exception):
            print(f"Error: {exc}")

        await client.start_polling()   # blocks; Ctrl-C to stop

asyncio.run(main())
```

---

## Filtering

### By GPS coordinates

```python
# Only alerts within 30 km of Petah Tikva
alerts = await client.get_alerts(lat=32.084, lon=34.888, radius_km=30)
```

### By city name

```python
# Hebrew or English (if you supplied translations)
alerts = await client.get_alerts(cities=["פתח תקווה", "תל אביב - מזרח"])
```

### By region

```python
alerts = await client.get_alerts(region="גוש דן")
```

---

## English City Names

Pass a translation dict when creating the client:

```python
translations = {
    "תל אביב - מזרח":          "Tel Aviv East",
    "פתח תקווה":                "Petah Tikva",
    "חיפה - כרמל ועיר תחתית":  "Haifa - Carmel",
}

async with OrefClient(city_translations=translations) as client:
    alerts = await client.get_alerts()
    for alert in alerts:
        print(alert.cities_en)   # English names for translated cities
```

---

## Precise GPS Coordinates

The oref city data doesn't always include exact lat/lon per city.
Supply your own overrides for accurate GPS filtering:

```python
async with OrefClient(
    coord_overrides={
        "פתח תקווה": (32.0840, 34.8878),
        "תל אביב - מזרח": (32.0760, 34.8090),
    }
) as client:
    alerts = await client.get_alerts(lat=32.084, lon=34.888, radius_km=10)
```

---

## Data Models

### `Alert`

| Field | Type | Description |
|---|---|---|
| `id` | `str` | Unique alert ID |
| `type` | `AlertType` | Enum: `missiles`, `earthquake`, `tsunami`, etc. |
| `cities_he` | `list[str]` | Hebrew city names from the API |
| `cities` | `list[City]` | Enriched city objects |
| `cities_en` | `list[str]` | English names (property, requires translations) |
| `instructions_he` | `str` | Safety instructions in Hebrew |
| `received_at` | `datetime` | UTC timestamp |
| `is_drill` | `bool` | True for drill alert types |

### `City`

| Field | Type | Description |
|---|---|---|
| `name_he` | `str` | Hebrew name |
| `name_en` | `str \| None` | English name (user-supplied) |
| `region_he` | `str \| None` | District/region in Hebrew |
| `lat` | `float \| None` | Latitude |
| `lon` | `float \| None` | Longitude |
| `countdown` | `int \| None` | Seconds to reach shelter |

### `AlertEvent`

| Field / Property | Type | Description |
|---|---|---|
| `alert` | `Alert` | The alert |
| `started_at` | `datetime` | When first detected |
| `ended_at` | `datetime \| None` | Set on `alert_end` events |
| `duration_seconds` | `float \| None` | Duration (property) |
| `previous_cities_he` | `list[str] \| None` | Set on `alert_update` |
| `added_cities` | `list[str]` | Cities added in update |
| `removed_cities` | `list[str]` | Cities removed in update |

### Alert Types

```python
from red_alert_il import AlertType

AlertType.missiles
AlertType.missiles_drill
AlertType.earthquake
AlertType.earthquake_drill
AlertType.tsunami
AlertType.tsunami_drill
AlertType.radiological_event
AlertType.hazardous_materials
AlertType.hostile_aircraft_intrusion
AlertType.terrorist_infiltration
AlertType.news_flash
AlertType.unknown
# ... and drill variants for each
```

---

## REST Server

Spin up an HTTP + WebSocket server:

```bash
python -m red_alert_il.rest                        # 0.0.0.0:8000
python -m red_alert_il.rest --host 127.0.0.1 --port 9000
```

### Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/alerts` | Current alerts (JSON) |
| `GET` | `/alerts?lat=&lon=&radius_km=` | GPS-filtered |
| `GET` | `/alerts?city=X&city=Y` | City-filtered |
| `GET` | `/alerts?region=גוש+דן` | Region-filtered |
| `GET` | `/health` | Health check |
| `WS` | `/alerts/stream` | Live push of alert events |

---

## City Data & Caching

City metadata (coordinates, region, shelter countdown) is fetched from
`oref.org.il` on first use and cached to disk at:

| OS | Path |
|---|---|
| Linux/Mac | `~/.cache/red_alert_il/cities.json` |
| Windows | `%LOCALAPPDATA%\red_alert_il\Cache\cities.json` |

The cache is refreshed automatically after 7 days (configurable):

```python
OrefClient(cache_ttl=3 * 24 * 60 * 60)  # 3 days
```

---

## Error Handling

```python
from red_alert_il import OrefClient, NetworkError, OutsideIsraelError

async with OrefClient() as client:

    @client.on("error")
    async def on_error(exc: Exception):
        if isinstance(exc, OutsideIsraelError):
            print("Not running from an Israeli IP")
        elif isinstance(exc, NetworkError):
            print("Network problem:", exc)
        else:
            raise exc
```

---

## Development

```bash
git clone https://github.com/yourusername/red-alert-il
cd red-alert-il
uv sync --all-extras
uv run pytest
uv run ruff check .
uv run mypy red_alert_il/
```

---

## License

Apache 2.0
