"""Write the API description (OpenAPI) to frontend/openapi.json, without starting the server.

Run with:  scripts\\gen_api_types.ps1     (also turns it into TypeScript types for the frontend)
Reads your .env like the API does; it does not connect to the database.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

DEFAULT_OUT = ROOT / "frontend" / "openapi.json"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    out = Path(args[0]) if args else DEFAULT_OUT
    from app.main import create_app

    spec = create_app().openapi()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"[ OK ] {len(spec.get('paths', {}))} API paths written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
