"""Allow `python -m red_alert_il.rest` to start the server."""

from __future__ import annotations

import argparse

if __name__ == "__main__":
    try:
        import uvicorn
    except ImportError as exc:
        raise ImportError(
            "uvicorn is required. Install with: pip install red-alert-il[rest]"
        ) from exc

    parser = argparse.ArgumentParser(description="red-alert-il REST server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()

    uvicorn.run(
        "red_alert_il.rest.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )
