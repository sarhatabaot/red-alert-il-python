"""Allow  python -m red_alert_il.rest  to start the server."""
from .app import __name__ as _  # noqa: F401

if __name__ == "__main__":
    from .app import app
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
