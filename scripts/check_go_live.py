"""Is LQA ready to go live? Checks settings, services, data and safety switches.

Run with:  scripts\\check_go_live.ps1

[FAIL] must be fixed before real students are contacted. [WARN] is worth a look.
Nothing is changed and nothing is sent. Secrets are never printed.
Exit code 0 = no FAIL, 1 = at least one FAIL.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

results: list[tuple[str, str, str]] = []


def check(level: str, label: str, detail: str = "") -> None:
    results.append((level, label, detail))


def ok(label: str, detail: str = "") -> None:
    check("OK", label, detail)


def latest_migration() -> str:
    names = sorted(p.name for p in (ROOT / "backend" / "migrations" / "versions").glob("0*.py"))
    return names[-1].split("_")[0] if names else "?"


def settings_checks(s) -> None:
    if s.is_production:
        ok("APP_ENV is production")
    else:
        detail = f"now '{s.app_env}': WhatsApp and email only go to test numbers / addresses"
        check("FAIL", "APP_ENV is not production", detail)
    try:
        s.check_api_secrets()
        ok("JWT_SECRET_KEY set")
    except ValueError as error:
        check("FAIL", "JWT_SECRET_KEY", str(error))
    if s.docs_enabled and s.is_production:
        check("WARN", "API docs (/docs) are on in production", "set API_DOCS_ENABLED=false")
    if s.ai_provider == "fake":
        check("FAIL", "AI_PROVIDER is fake", "set it to azure for real conversations")
    elif s.ai_config_problems():
        check("FAIL", "AI settings", "; ".join(s.ai_config_problems()))
    else:
        ok("AI settings")
    problems = s.whatsapp_live_send_problems()
    if problems:
        check("FAIL", "WhatsApp live sending", "; ".join(problems))
    else:
        ok("WhatsApp live sending")
    if s.is_production and s.whatsapp_test_only:
        detail = "only WHATSAPP_TEST_NUMBERS get messages; WHATSAPP_RECIPIENTS=all to go live"
        check("WARN", "WhatsApp recipients: test numbers only", detail)
    if s.is_production and s.email_enabled and s.email_test_only:
        detail = "only EMAIL_TEST_RECIPIENTS receive emails; set EMAIL_RECIPIENTS=all to go live"
        check("WARN", "Email recipients: test addresses only", detail)
    if s.email_enabled:
        problems = s.email_live_send_problems()
        if problems:
            check("FAIL", "Email live sending", "; ".join(problems))
        else:
            ok("Email live sending", f"sign-in: {s.graph_auth_mode}")
    else:
        check("WARN", "Email is off", "campaign email steps are skipped until EMAIL_ENABLED=true")
    for name in ("app_public_url", "email_public_base_url"):
        value = getattr(s, name)
        if not value:
            level = "WARN" if name == "app_public_url" else ("FAIL" if s.email_enabled else "WARN")
            check(level, f"{name.upper()} is not set")
        elif not value.startswith("https://"):
            check("FAIL", f"{name.upper()} must start with https:// in production")
        else:
            ok(name.upper(), value)
    if s.alert_email_list:
        ok("ALERT_EMAILS", f"{len(s.alert_email_list)} address(es)")
    else:
        check("WARN", "ALERT_EMAILS is not set", "nobody is emailed when something stops")
    problems = s.kb_storage_problems()
    if problems:
        check("FAIL", "Knowledge-base file storage", "; ".join(problems))
    elif s.kb_storage == "local":
        detail = "files are kept on this server's disk; in Azure use KB_STORAGE=blob"
        check("WARN", "Knowledge-base file storage is local", detail)
    else:
        ok("Knowledge-base file storage", f"blob: {s.kb_blob_container}")
    if not s.routing_enabled:
        check("WARN", "ROUTING_ENABLED is false", "leads are not given to counsellors")
    if (ROOT / "frontend" / "dist" / "index.html").is_file():
        ok("Web app built (frontend\\dist)")
    else:
        check("FAIL", "Web app not built", "run: cd frontend; npm run build")


def service_checks() -> bool:
    from app.core.health import check_database, check_redis, migration_version

    db = check_database()
    if not db.ok:
        check("FAIL", "PostgreSQL", db.error or "not reachable")
        return False
    ok("PostgreSQL")
    current, latest = migration_version(), latest_migration()
    if current != latest:
        check(
            "FAIL", "Database migrations", f"at {current}, latest is {latest}: scripts\\migrate.ps1"
        )
    else:
        ok("Database migrations", current or "")
    redis = check_redis()
    if redis.ok:
        ok("Memurai / Redis")
    else:
        check("FAIL", "Memurai / Redis", redis.error or "not reachable")
    return True


def data_checks(s) -> None:
    from sqlalchemy import func, select

    from app.db.session import session_scope
    from app.models import Campaign, Lead, MessageTemplate, StaffUser
    from app.services import campaign_service, console_leads

    with session_scope() as session:
        admins = session.scalar(
            select(func.count(StaffUser.id)).where(StaffUser.role == "admin", StaffUser.is_active)
        )
        if admins:
            ok("Admin accounts", str(admins))
        else:
            check("FAIL", "No active admin", "scripts\\create_admin.ps1")
        counsellors = session.scalar(
            select(func.count(StaffUser.id)).where(
                StaffUser.role == "counsellor", StaffUser.is_active, StaffUser.is_available
            )
        )
        if counsellors:
            ok("Counsellors on shift", str(counsellors))
        else:
            check("FAIL", "No counsellor is active and on shift", "add them on the Staff page")
        approved = session.scalars(
            select(MessageTemplate).where(
                MessageTemplate.approval_status == "approved", MessageTemplate.is_active
            )
        ).all()
        whatsapp = [t for t in approved if t.channel == "whatsapp"]
        if whatsapp:
            ok("Approved WhatsApp templates", ", ".join(sorted({t.code for t in whatsapp})))
        else:
            check("FAIL", "No approved WhatsApp template", "Message templates page")
        for template in approved:
            bad = campaign_service.template_placeholder_problems(template)
            if bad:
                check("FAIL", f"Template {template.code} ({template.language})",
                      "uses " + ", ".join(bad) + ", which LQA can't fill in")  # fmt: skip
        for campaign in session.scalars(select(Campaign).where(Campaign.status == "running")):
            problems = campaign_service.launch_problems(session, campaign)
            if problems:
                check("FAIL", f"Running campaign '{campaign.name}'", "; ".join(problems))
        tests = session.scalar(
            select(func.count(Lead.id)).where(Lead.lead_source == console_leads.TEST_SOURCE)
        )
        if tests:
            check("WARN", f"{tests} test console lead(s) in the database",
                  "they are never contacted; clean up when you like")  # fmt: skip


def backup_checks() -> None:
    folder = ROOT / "backups"
    dumps = (
        sorted(folder.glob("lqa-*.dump"), key=lambda p: p.stat().st_mtime)
        if folder.is_dir()
        else []
    )
    if not dumps:
        check("FAIL", "No database backup yet", "run scripts\\backup_db.ps1 and schedule it daily")
        return
    age_hours = (time.time() - dumps[-1].stat().st_mtime) / 3600
    if age_hours > 26:
        check(
            "WARN",
            "Last database backup is old",
            f"{age_hours:.0f} hours ago: is the daily task on?",
        )
    else:
        ok("Database backup", f"{dumps[-1].name} ({age_hours:.0f} h ago)")


def main() -> int:
    from app.core.config import get_settings

    settings = get_settings()
    settings_checks(settings)
    if service_checks():
        try:
            data_checks(settings)
        except Exception as error:  # noqa: BLE001 - shown as a problem
            check("FAIL", "Data checks", type(error).__name__ + ": " + str(error)[:200])
    backup_checks()
    for level, label, detail in results:
        print(f"[{level:4}] {label}" + (f": {detail}" if detail else ""))
    fails = sum(1 for level, _l, _d in results if level == "FAIL")
    warns = sum(1 for level, _l, _d in results if level == "WARN")
    print()
    print(f"{fails} to fix, {warns} to check." if fails or warns else "Ready to go live.")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
