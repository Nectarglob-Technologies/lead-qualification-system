"""Process verified WhatsApp webhook events and, when live sending is enabled, queued sends.

Run with:  scripts\\whatsapp_worker.ps1              one round, then stop
           scripts\\whatsapp_worker.ps1 --loop       keep running (Ctrl+C to stop)
           scripts\\whatsapp_worker.ps1 --loop --interval 10
           scripts\\whatsapp_worker.ps1 --review     list messages from unknown numbers

Each round: inbound events -> agent; messages stuck in 'sending' -> "delivery unknown";
queued messages sent (only when WHATSAPP_LIVE_SEND_ENABLED=true; outside production, or while
WHATSAPP_RECIPIENTS=test, only to WHATSAPP_TEST_NUMBERS); review rows older than
WHATSAPP_REVIEW_DAYS lose their text/number.
The background jobs (scripts\\run_worker.ps1 + run_scheduler.ps1) run the same round every
10 seconds; use this script for a manual round or when the background jobs are not running.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.core.config import get_settings  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.jobs import rounds  # noqa: E402
from app.services import whatsapp_service as service  # noqa: E402


def one_round(settings, limit: int) -> str:
    result = rounds.whatsapp_round(settings, limit=limit)
    parts = [f"{result['events']} webhook events", f"sent {result['sent']} WhatsApp messages"]
    if result["delivery_unknown"]:
        parts.append(f"{result['delivery_unknown']} marked delivery unknown")
    if result["review_cleaned"]:
        parts.append(f"{result['review_cleaned']} old review rows cleaned")
    return "Processed " + "; ".join(parts) + "."


def show_review(limit: int) -> int:
    with session_scope() as session:
        rows = service.review_events(session, limit=limit)
        if not rows:
            print("No messages from unknown numbers.")
            return 0
        for event in rows:
            data = event.payload or {}
            number = data.get("from_number") or "(removed)"
            text = (data.get("text") or "(removed)")[:60]
            print(f"#{event.id}  {event.received_at:%Y-%m-%d %H:%M}  {number:<15} {text}")
            print(f"      {event.last_error}")
    print("To process one again after adding the number to a lead: POST "
          "/api/v1/whatsapp/review/{id}/retry")  # fmt: skip
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="one round, then stop (default)")
    parser.add_argument("--loop", action="store_true", help="keep running until Ctrl+C")
    parser.add_argument("--interval", type=float, default=5, help="seconds between rounds")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--review", action="store_true", help="list unknown-number messages")
    args = parser.parse_args()
    settings = get_settings()
    if not settings.whatsapp_enabled:
        print("WhatsApp is disabled; webhook inbox processing stopped.")
        return 2
    if args.review:
        return show_review(args.limit)
    problems = settings.whatsapp_live_send_problems()
    if settings.whatsapp_live_send_enabled and problems:
        print("[WARN] Live sending is on but not ready: " + "; ".join(problems))
    elif not settings.whatsapp_live_send_enabled:
        print("Live sending is off (WHATSAPP_LIVE_SEND_ENABLED=false): replies stay queued.")
    try:
        while True:
            try:
                print(one_round(settings, args.limit), flush=True)
            except Exception as exc:  # noqa: BLE001 - never print URLs, secrets or messages
                print(
                    "[FAIL] WhatsApp round failed; details are hidden to protect credentials "
                    f"and message data ({type(exc).__name__}).",
                    flush=True,
                )
                if not args.loop:
                    return 1
            if not args.loop:
                return 0
            time.sleep(max(1.0, args.interval))  # --loop: try again next round
    except KeyboardInterrupt:
        print("Stopped.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
