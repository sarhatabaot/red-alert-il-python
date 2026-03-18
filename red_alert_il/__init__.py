"""
red-alert-il
============
Async Python client for the Pikud Haoref (Home Front Command) alert API.

    from red_alert_il import OrefClient
"""

from .client import OrefClient
from .exceptions import CityDataError, NetworkError, OrefError, OutsideIsraelError, ParseError
from .models import Alert, AlertEvent, AlertType, City

__all__ = [
    "OrefClient",
    # Models
    "Alert",
    "AlertEvent",
    "AlertType",
    "City",
    # Exceptions
    "OrefError",
    "NetworkError",
    "OutsideIsraelError",
    "ParseError",
    "CityDataError",
]

__version__ = "0.1.0"
