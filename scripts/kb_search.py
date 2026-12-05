"""Search the knowledge base the way the agent will (Step 15). Reads only.

Run with:  scripts\\kb_search.ps1 "online MBA fees and EMI" --programme NVU-OMBA
           scripts\\kb_search.ps1 "kya EMI milega?" --limit 3
"""

from __future__ import annotations

import argparse
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kb_search", description=__doc__.splitlines()[0])
    parser.add_argument("question")
    parser.add_argument("--programme", help="programme code (general documents always count)")
    parser.add_argument("--limit", type=int, help="pieces to show (default KB_SEARCH_RESULTS)")
    args = parser.parse_args(argv)

    from app.ai.errors import AIError
    from app.ai.gateway import build_gateway
    from app.core.config import get_settings
    from app.core.logging import setup_logging
    from app.db.session import get_sessionmaker
    from app.services import kb_search

    settings = get_settings()
    setup_logging(settings)
    gateway = build_gateway(settings)
    session = get_sessionmaker()()
    try:
        result = kb_search.search(
            session,
            gateway,
            args.question,
            programme_code=args.programme.upper() if args.programme else None,
            limit=args.limit or settings.kb_search_results,
        )
    except (ValueError, AIError) as error:
        print(f"[FAIL] {error}")
        return 1
    finally:
        session.close()
    print(f"Question : {result.query}")
    print(f"Words    : {result.words}")
    print(f"Mode     : {result.mode} ({result.embedding_model})")
    for warning in result.warnings:
        print(f"[WARN] {warning}")
    print("-" * 72)
    if not result.hits:
        print("No piece found. Is the right document uploaded, active and not expired?")
        return 0
    for hit in result.hits:
        where = ", ".join(
            part
            for part in (
                hit.section and f"section '{hit.section}'",
                hit.page_no and f"page {hit.page_no}",
                hit.programme_code or "general",
            )
            if part
        )
        print(f"{hit.rank}. [{hit.score:.4f}] #{hit.document_id} {hit.title} ({where})")
        for line in textwrap.wrap(hit.content, 96)[:6]:
            print(f"     {line}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
