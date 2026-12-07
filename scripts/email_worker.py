"""Send queued emails and check the LQA folder (Email Phase A, Outlook / Microsoft 365).

Run with:  scripts\\email_worker.ps1 --check      test the set-up: sign-in, mailbox access,
                                                  the LQA folder (sends nothing)
           scripts\\email_worker.ps1              one round, then stop
           scripts\\email_worker.ps1 --loop       keep running (Ctrl+C to stop)

Each round: emails stuck in 'sending' -> "delivery unknown"; queued emails sent (only when
EMAIL_LIVE_SEND_ENABLED=true; outside production, or while EMAIL_RECIPIENTS=test, only to
EMAIL_TEST_RECIPIENTS); then the EMAIL_READ_FOLDER folder (default LQA) is read from where the
last check stopped. No other folder is read, and nothing in the mailbox is changed.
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
from app.integrations.email.errors import EmailError  # noqa: E402
from app.integrations.email.graph import GraphMailClient  # noqa: E402
from app.jobs import rounds  # noqa: E402


def make_client(settings) -> GraphMailClient:
    return rounds.email_client(settings)


def one_round(settings, limit: int, poll_every: float, last_poll: list[float]) -> str:
    read = time.monotonic() - last_poll[0] >= poll_every
    result = rounds.email_round(settings, limit=limit, read_mailbox=read)
    if read:
        last_poll[0] = time.monotonic()
    if "skipped" in result:
        return "Email: " + result["skipped"] + "."
    parts = []
    if result.get("delivery_unknown"):
        parts.append(f"{result['delivery_unknown']} marked delivery unknown")
    if "sent" in result:
        parts.append(f"sent {result['sent']} emails")
    if read:
        parts.append(
            f"{settings.email_read_folder}: {result['read']} read, {result['replies']} replies, "
            f"{result['bounces']} bounces, {result['skipped']} skipped"
        )
    return "Email: " + ("; ".join(parts) if parts else "nothing to do") + "."


def check(settings) -> int:
    problems = settings.email_config_problems()
    if problems:
        for problem in problems:
            print(f"[FAIL] {problem}")
        return 1
    print(f"Mailbox:  {settings.email_mailbox}")
    try:
        with make_client(settings) as client:
            folder_id = client.find_folder(settings.email_read_folder)
            print(f"[OK]   Signed in and found the folder {settings.email_read_folder!r}")
            items, _link = client.delta(folder_id, None)
            print(f"[OK]   The folder can be read ({len(items)} messages in it now)")
    except EmailError as error:
        print(f"[FAIL] {error}")
        return 1
    send = settings.email_live_send_problems()
    if send:
        print("[INFO] Sending is off or not ready: " + "; ".join(send))
    else:
        where = "anyone" if settings.is_production else ", ".join(
            settings.email_test_recipient_list
        )  # fmt: skip
        print(f"[OK]   Live sending is on (to: {where})")
    print("Nothing was sent; the mailbox was not changed.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="test the set-up, send nothing")
    parser.add_argument("--once", action="store_true", help="one round, then stop (default)")
    parser.add_argument("--loop", action="store_true", help="keep running until Ctrl+C")
    parser.add_argument("--interval", type=float, default=10, help="seconds between rounds")
    parser.add_argument("--poll", type=float, default=60, help="seconds between folder checks")
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()
    settings = get_settings()
    if not settings.email_enabled:
        print("Email is disabled (EMAIL_ENABLED=false); nothing to do.")
        return 2
    if args.check:
        return check(settings)
    problems = settings.email_config_problems()
    if problems:
        print("[FAIL] Email is not set up: " + "; ".join(problems))
        return 1
    if not settings.email_live_send_enabled:
        print("Live sending is off (EMAIL_LIVE_SEND_ENABLED=false): emails stay queued.")
    last_poll = [-1e9]
    try:
        while True:
            try:
                print(one_round(settings, args.limit, args.poll, last_poll), flush=True)
            except Exception as exc:  # noqa: BLE001 - never print secrets or email text
                message = str(exc) if isinstance(exc, EmailError) else type(exc).__name__
                print(f"[FAIL] Email round failed ({message}).", flush=True)
                if not args.loop:
                    return 1
            if not args.loop:
                return 0
            time.sleep(max(1.0, args.interval))
    except KeyboardInterrupt:
        print("Stopped.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
