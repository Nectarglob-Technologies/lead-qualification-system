"""Create an admin user (use this once to create the first admin).

Run with:  scripts\\create_admin.ps1
           scripts\\create_admin.ps1 --name "Anjali Rao" --email anjali@example.com

The password is typed twice and hidden. Uses the application login (lq_app).
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def ask_password() -> str | None:
    first = getpass.getpass("Password (hidden, at least 10 characters): ")
    second = getpass.getpass("Repeat password: ")
    if first != second:
        print("[FAIL] The two passwords do not match.")
        return None
    return first


def print_app_error(exc) -> None:
    print(f"[FAIL] {exc.message}")
    if isinstance(exc.details, list):
        for item in exc.details:
            print(f"       - {item}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="create_admin", description="Create an admin user")
    parser.add_argument("--name", help="full name")
    parser.add_argument("--email", help="login email")
    args = parser.parse_args(argv)

    from app.core.errors import AppError
    from app.db.session import session_scope
    from app.models.enums import StaffRole
    from app.services.auth_service import create_staff_user

    name = (args.name or input("Full name: ")).strip()
    email = (args.email or input("Email (used to log in): ")).strip()
    password = ask_password()
    if password is None:
        return 1

    try:
        with session_scope() as session:
            user = create_staff_user(
                session, full_name=name, email=email, password=password, role=StaffRole.ADMIN
            )
            user_id = user.id
    except AppError as exc:
        print_app_error(exc)
        return 1

    print(f"[ OK ] Admin user created: {name} <{email}> (id {user_id})")
    print("       Log in at http://127.0.0.1:8000/docs with the Authorize button.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
