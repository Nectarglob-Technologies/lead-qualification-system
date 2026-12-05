"""Back up the lead_qualification database (pg_dump, custom format) and keep the newest N.

Run with:  scripts\\backup_db.ps1            (daily: scripts\\install_services.ps1 sets it up)
           scripts\\backup_db.ps1 --keep 30

Writes backups\\lqa-YYYYMMDD-HHMM.dump with the admin login from .env (DB_ADMIN_USER).
Restore (to an EMPTY database):  pg_restore -d lead_qualification -U postgres <file>
Copy the backups folder to another disk or OneDrive: a backup on the same disk is not enough.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def find_pg_dump() -> str | None:
    found = shutil.which("pg_dump")
    if found:
        return found
    base = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "PostgreSQL"
    for version in ("18", "17", "16"):
        candidate = base / version / "bin" / "pg_dump.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="backup_db")
    parser.add_argument("--keep", type=int, default=14, help="how many backups to keep")
    parser.add_argument("--folder", default=str(ROOT / "backups"))
    args = parser.parse_args(argv)

    from app.core.config import get_settings

    settings = get_settings()
    pg_dump = find_pg_dump()
    if pg_dump is None:
        print("[FAIL] pg_dump not found (PostgreSQL bin folder not on PATH)")
        return 1
    user = settings.db_admin_user or settings.db_user
    secret = settings.db_admin_password if settings.db_admin_user else settings.db_password
    folder = Path(args.folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"lqa-{datetime.now():%Y%m%d-%H%M}.dump"
    env = {**os.environ, "PGPASSWORD": secret.get_secret_value() if secret else ""}
    command = [
        pg_dump, "-h", settings.db_host, "-p", str(settings.db_port), "-U", user,
        "-d", settings.db_name, "-Fc", "-f", str(target),
    ]  # fmt: skip
    result = subprocess.run(command, env=env, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        target.unlink(missing_ok=True)
        print("[FAIL] pg_dump failed: " + (result.stderr.strip().splitlines() or ["?"])[-1])
        return 1
    size = target.stat().st_size / 1024 / 1024
    print(f"[OK] {target} ({size:.1f} MB)")
    dumps = sorted(folder.glob("lqa-*.dump"), key=lambda p: p.stat().st_mtime)
    for old in dumps[: max(0, len(dumps) - args.keep)]:
        old.unlink()
        print(f"[OK] removed old backup {old.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
