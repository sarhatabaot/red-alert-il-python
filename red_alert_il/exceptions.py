"""
red_alert_il.exceptions
-----------------------
Typed exception hierarchy for red-alert-il.
"""


class OrefError(Exception):
    """Base exception for all red-alert-il errors."""


class NetworkError(OrefError):
    """Raised when an HTTP request to oref.org.il fails."""

    def __init__(self, message: str, cause: BaseException | None = None) -> None:
        super().__init__(message)
        self.cause = cause


class OutsideIsraelError(OrefError):
    """
    Raised when the oref.org.il endpoint is unreachable because the
    caller's IP address is not routed through Israel.

    The Pikud Haoref API only responds to Israeli IP addresses.
    """


class ParseError(OrefError):
    """Raised when the API response cannot be parsed."""

    def __init__(self, message: str, raw: str | bytes | None = None) -> None:
        super().__init__(message)
        self.raw = raw


class CityDataError(OrefError):
    """Raised when city coordinate data cannot be fetched or parsed."""
