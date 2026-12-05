"""Database migrations made simple (wraps Alembic).

Run through scripts\\migrate.ps1:

    scripts\\migrate.ps1 current                  show the database's migration version (read-only)
    scripts\\migrate.ps1 history                  list all migrations (reads files only)
    scripts\\migrate.ps1 stamp --sql              PREVIEW: print the SQL, do not connect
    scripts\\migrate.ps1 stamp                    mark an existing database as baseline 0001 (once)
    scripts\\migrate.ps1 upgrade --sql            PREVIEW the SQL of pending migrations
    scripts\\migrate.ps1 upgrade                  apply all new migrations
    scripts\\migrate.ps1 downgrade 0002:0001 --sql  PREVIEW undoing 0002 (offline needs from:to)
    scripts\\migrate.ps1 downgrade -1             undo the last migration
    scripts\\migrate.ps1 new "add x column"       create a new, empty migration file (no DB change)

Connecting commands use the admin login from .env (DB_ADMIN_USER / DB_ADMIN_PASSWORD).
--sql previews never connect, so they do not need the admin password.
stamp / upgrade / downgrade also make lq.alembic_version read-only for the app login.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TextIO

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from app.db.migration_support import WRITE_COMMANDS  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="migrate", description="Database migrations")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("current", help="show the current migration version (read-only)")
    sub.add_parser("history", help="list migrations (reads files only)")

    stamp = sub.add_parser("stamp", help="mark the database as being at a version (default 0001)")
    stamp.add_argument("revision", nargs="?", default="0001")

    up = sub.add_parser("upgrade", help="apply migrations (default: all)")
    up.add_argument("revision", nargs="?", default="head")

    down = sub.add_parser("downgrade", help="undo migrations, e.g. -1 (offline: from:to)")
    down.add_argument("revision")

    for p in (stamp, up, down):
        p.add_argument(
            "--sql",
            action="store_true",
            help="print the SQL instead of running it (no database connection)",
        )

    new = sub.add_parser("new", help="create a new empty migration file")
    new.add_argument("message")
    return parser


def needs_admin_login(args: argparse.Namespace) -> bool:
    """Commands that connect to the database need DB_ADMIN_USER / DB_ADMIN_PASSWORD."""
    if args.command in ("history", "new"):
        return False
    return not getattr(args, "sql", False)


def restricts_version_table(args: argparse.Namespace) -> bool:
    """Only writing commands apply the read-only permission on lq.alembic_version."""
    return args.command in WRITE_COMMANDS


def main(argv: list[str] | None = None, output: TextIO | None = None) -> int:
    args = build_parser().parse_args(argv)

    from alembic import command
    from alembic.config import Config

    from app.core.config import get_settings

    if needs_admin_login(args):
        try:
            get_settings().database_admin_url  # noqa: B018 - fail early with a clear message
        except ValueError as exc:
            print(f"[FAIL] {exc}")
            return 1

    stream = output or sys.stdout
    cfg = Config(str(ROOT / "backend" / "alembic.ini"), output_buffer=stream, stdout=stream)
    cfg.attributes["restrict_version_table"] = restricts_version_table(args)
    sql = getattr(args, "sql", False)

    if sql:
        print(
            "-- PREVIEW ONLY: nothing below has been run. No database connection was made.",
            file=stream,
        )

    if args.command == "current":
        command.current(cfg, verbose=True)
    elif args.command == "history":
        command.history(cfg, verbose=False)
    elif args.command == "stamp":
        command.stamp(cfg, args.revision, sql=sql)
        if not sql:
            print(f"Database marked as migration version {args.revision}.", file=stream)
    elif args.command == "upgrade":
        command.upgrade(cfg, args.revision, sql=sql)
    elif args.command == "downgrade":
        command.downgrade(cfg, args.revision, sql=sql)
    elif args.command == "new":
        command.revision(cfg, message=args.message)
    return 0


if __name__ == "__main__":
    sys.exit(main())
