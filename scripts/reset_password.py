"""Set a new password for a staff user, unlock the account and log them out everywhere.

Run with:  scripts\\reset_password.ps1 --email counsellor@example.com

The new password is typed twice and hidden. Uses the application login (lq_app).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reset_password", description="Reset a password")
    parser.add_argument("--email", help="login email of the staff user")
    args = parser.parse_args(argv)

    from app.core.errors import AppError
    from app.db.session import session_scope
    from app.services.auth_service import reset_password
    from scripts.create_admin import ask_password, print_app_error

    email = (args.email or input("Email of the staff user: ")).strip()
    password = ask_password()
    if password is None:
        return 1

    try:
        with session_scope() as session:
            user = reset_password(session, email, password)
            name = user.full_name
    except AppError as exc:
        print_app_error(exc)
        return 1

    print(f"[ OK ] Password reset for {name} <{email}>. The account is unlocked;")
    print("       existing logins for this user no longer work.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
