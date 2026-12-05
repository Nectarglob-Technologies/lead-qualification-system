"""Embed knowledge-base pieces again with the current embedding model (Step 15).

Needed once after switching from the offline (fake) model to the real Azure deployment
(AI_PROVIDER=foundry, AI_EMBED_DEPLOYMENT): until then those pieces are found by words only.

Run with:  scripts\\kb_reindex.ps1          only pieces embedded with another model
           scripts\\kb_reindex.ps1 --all    every piece (costs embedding tokens)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kb_reindex", description=__doc__.splitlines()[0])
    parser.add_argument("--all", action="store_true", help="every piece, not only stale ones")
    args = parser.parse_args(argv)

    from app.ai.errors import AIError
    from app.ai.gateway import build_gateway
    from app.core.config import get_settings
    from app.core.logging import setup_logging
    from app.db.session import get_sessionmaker
    from app.services import kb_search, kb_service

    settings = get_settings()
    setup_logging(settings)
    gateway = build_gateway(settings)
    session = get_sessionmaker()()
    try:
        current = kb_search.model_id(gateway)
        stale = kb_search.stale_pieces(session, current)
        print(f"Current embedding model: {current}; pieces with another model: {stale}")
        if not stale and not args.all:
            print("[ OK ] Nothing to do.")
            return 0
        result = kb_service.reembed(session, gateway=gateway, only_stale=not args.all)
        session.commit()
    except AIError as error:
        session.rollback()
        print(f"[FAIL] {error}")
        return 1
    finally:
        session.close()
    print(f"[ OK ] {result['pieces']} pieces embedded with {result['embedding_model']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
