"""Start the API server (uvicorn) with the host and port from .env.

Run with:  scripts\\run_api.ps1          (auto-reload on code changes)
           scripts\\run_api.ps1 -NoReload
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_api", description="Start the API server")
    parser.add_argument("--no-reload", action="store_true", help="do not restart on code changes")
    args = parser.parse_args(argv)

    import uvicorn

    from app.core.config import get_settings

    settings = get_settings()
    docs = "on" if settings.docs_enabled else "off"
    print(f"API:  http://{settings.api_host}:{settings.api_port}")
    print(f"Docs: http://{settings.api_host}:{settings.api_port}/docs  ({docs})")
    print("Stop with Ctrl+C")

    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host=settings.api_host,
        port=settings.api_port,
        reload=not args.no_reload,
        reload_dirs=[str(BACKEND / "app")],  # not backend\.venv (thousands of files)
        app_dir=str(BACKEND),
        log_config=None,  # keep our logging setup (app/core/logging.py)
        access_log=False,  # our middleware writes the access log
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
