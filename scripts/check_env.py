"""Check that the local development environment is ready.

Run with:  scripts\\check_env.ps1   (or: python scripts/check_env.py inside the venv)

Checks: Python version, virtual environment, installed packages, .env settings,
PostgreSQL (lead_qualification as lq_app), Memurai/Redis and the AI settings.
The AI line only checks settings; scripts\\ai_check.ps1 makes a real test call.
Exit code 0 = everything OK, 1 = at least one problem.
Output is plain ASCII so it displays correctly in any Windows console.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

# Allow running directly as "python scripts/check_env.py" before/without an editable install
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

MIN_PYTHON = (3, 12)
REQUIRED_PACKAGES = {
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "sqlalchemy": "sqlalchemy",
    "psycopg": "psycopg[binary]",
    "alembic": "alembic",
    "pydantic": "pydantic",
    "pydantic_settings": "pydantic-settings",
    "redis": "redis",
    "celery": "celery",
    "pgvector": "pgvector",
    "jwt": "pyjwt",
    "pwdlib": "pwdlib[argon2]",
    "argon2": "pwdlib[argon2]",
    "openai": "openai",
    "anthropic": "anthropic",
    "openpyxl": "openpyxl",
    "pypdf": "pypdf",
    "docx": "python-docx",
    "msal": "msal",
    "httpx": "httpx",
}


def line(ok: bool | None, label: str, detail: str = "") -> str:
    tag = "[ OK ]" if ok else ("[WARN]" if ok is None else "[FAIL]")
    return f"{tag} {label:<26} {detail}".rstrip()


def check_python(version: tuple[int, ...] = sys.version_info[:3]) -> tuple[bool, str]:
    text = ".".join(str(p) for p in version)
    if tuple(version[:2]) < MIN_PYTHON:
        return False, f"{text} (3.12 or later is required)"
    return True, text


def in_virtualenv() -> bool:
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix)


def missing_packages() -> list[str]:
    missing = []
    for module, pip_name in REQUIRED_PACKAGES.items():
        try:
            importlib.import_module(module)
        except ImportError:
            missing.append(pip_name)
    return missing


def ai_settings_status(settings) -> tuple[bool | None, str]:
    """(True/None/False, detail) for the AI settings. No network call."""
    if settings.ai_provider == "fake":
        return None, "fake provider (offline); set AI_PROVIDER=foundry for real calls"
    problems = settings.ai_config_problems()
    if problems:
        return False, "; ".join(problems)
    embed = settings.ai_embed_deployment or "no embeddings deployment"
    return True, (
        f"foundry, chat={settings.ai_chat_deployment} ({settings.ai_chat_api}), embed={embed}"
    )


def main() -> int:
    print("Lead Qualification Agent - environment check")
    print("-" * 60)
    problems = 0

    ok, detail = check_python()
    print(line(ok, "Python", detail))
    problems += not ok

    venv = in_virtualenv()
    print(line(venv, "Virtual environment", sys.prefix if venv else "not active - run setup.ps1"))
    problems += not venv

    missing = missing_packages()
    packages_detail = "all installed" if not missing else "missing: " + ", ".join(missing)
    print(line(not missing, "Packages", packages_detail))
    problems += bool(missing)

    env_file = ROOT / "backend" / ".env"
    missing = "not found - copy backend\\.env.example to backend\\.env"
    env_detail = str(env_file) if env_file.exists() else missing
    print(line(env_file.exists(), ".env file", env_detail))
    problems += not env_file.exists()

    if missing and ("pydantic-settings" in missing or "pydantic" in missing):
        print("-" * 60)
        print("Install the packages first (scripts\\setup.ps1), then run this check again.")
        return 1

    from app.core.config import get_settings
    from app.core.connectivity import check_database, check_redis

    try:
        settings = get_settings()
    except Exception as exc:  # noqa: BLE001
        print(line(False, "Settings", f"invalid .env: {exc}"))
        return 1
    print(line(True, "Settings", f"APP_ENV={settings.app_env}, DB={settings.database_url_masked}"))
    if settings.db_password.get_secret_value() in ("", "change-me"):
        print(line(None, "DB_PASSWORD", "still the placeholder - set the lq_app password in .env"))

    try:
        settings.check_api_secrets()
        print(line(True, "JWT_SECRET_KEY", "set (value hidden)"))
    except ValueError as exc:
        print(line(False, "JWT_SECRET_KEY", str(exc)))
        problems += 1

    ok, detail = ai_settings_status(settings)
    print(line(ok, "AI gateway", detail))
    problems += ok is False

    for result in (check_database(settings), check_redis(settings)):
        print(line(result.ok, result.name, result.detail))
        for warning in result.warnings:
            print(line(None, "", warning))
        problems += not result.ok

    print("-" * 60)
    if problems:
        print(f"{problems} problem(s) found. Fix the [FAIL] lines above and run the check again.")
        return 1
    print("All checks passed. The environment is ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
