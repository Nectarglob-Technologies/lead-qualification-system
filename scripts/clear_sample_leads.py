"""Remove SAMPLE leads (from CSV imports) before going live. Previews first; deletes nothing
unless you add --apply and type DELETE.

Run with:  scripts\\clear_sample_leads.ps1                      list import batches
           scripts\\clear_sample_leads.ps1 --all-batches        preview: what would go
           scripts\\clear_sample_leads.ps1 --batch 3 --batch 4  preview for chosen batches
           scripts\\clear_sample_leads.ps1 --all-batches --apply   delete (asks to type DELETE)
           scripts\\clear_sample_leads.ps1 --all-leads              preview: every lead
           scripts\\clear_sample_leads.ps1 --all-leads --apply      delete every lead

What is removed: leads whose every source record came from the chosen import batches, with
everything that belongs to them (chats, messages, answers, scores, consents, assignments,
outcomes, callbacks, campaign enrolments), and the chosen batch records.
What is kept: staff, programmes, questions, templates, cadences, campaigns, the
do-not-contact list, the audit log, and any lead that also came from the CRM or another batch.
--include-test also removes test console leads.
--all-leads removes EVERY lead (any source: CSV, CRM, website, WhatsApp, test), every import
batch record and the WhatsApp inbox (raw incoming events): a completely empty lead database.

Needs a backup made in the last 2 hours (scripts\\backup_db.ps1), unless --no-backup-check.
One transaction: either everything listed is removed, or nothing.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

BACKUP_MAX_AGE_HOURS = 2


def _recent_backup() -> Path | None:
    folder = ROOT / "backups"
    if not folder.is_dir():
        return None
    dumps = sorted(folder.glob("lqa-*.dump"), key=lambda p: p.stat().st_mtime)
    if dumps and time.time() - dumps[-1].stat().st_mtime < BACKUP_MAX_AGE_HOURS * 3600:
        return dumps[-1]
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="clear_sample_leads")
    parser.add_argument("--batch", type=int, action="append", default=[], help="import batch id")
    parser.add_argument("--all-batches", action="store_true", help="every CSV import batch")
    parser.add_argument("--include-test", action="store_true", help="also test console leads")
    parser.add_argument(
        "--all-leads", action="store_true", help="every lead, every batch, the WhatsApp inbox"
    )
    parser.add_argument("--apply", action="store_true", help="really delete (asks first)")
    parser.add_argument("--yes", action="store_true", help="do not ask (with --apply)")
    parser.add_argument("--no-backup-check", action="store_true")
    args = parser.parse_args(argv)

    from sqlalchemy import delete, func, select, update

    from app.db.session import session_scope
    from app.models import (
        AiAnalysis,
        Assignment,
        Callback,
        CampaignEnrollment,
        ConsentRecord,
        Conversation,
        CrmHistory,
        Disposition,
        ImportBatch,
        Lead,
        LeadSourceRecord,
        Message,
        QualificationAnswer,
        ScoreHistory,
        Touchpoint,
        WhatsAppWebhookEvent,
    )
    from app.services import console_leads
    from app.services.changes import audit

    with session_scope() as session:
        batches = session.execute(
            select(
                ImportBatch.id,
                ImportBatch.file_name,
                ImportBatch.created_at,
                ImportBatch.status,
                ImportBatch.imported_rows,
            ).order_by(ImportBatch.id)  # fmt: skip
        ).all()
        if args.all_leads:
            args.all_batches = True
        if not args.batch and not args.all_batches and not args.include_test:
            print("Import batches (choose with --batch N or --all-batches):")
            for b in batches:
                leads = session.scalar(
                    select(func.count(func.distinct(LeadSourceRecord.lead_id))).where(
                        LeadSourceRecord.import_batch_id == b.id
                    )
                )
                print(f"  {b.id:>4}  {b.created_at:%d %b %Y %H:%M}  {b.status:<10} "
                      f"{b.imported_rows:>6} rows  {leads:>6} leads  {b.file_name}")  # fmt: skip
            return 0
        chosen = [b.id for b in batches] if args.all_batches else args.batch
        unknown = set(chosen) - {b.id for b in batches}
        if unknown:
            print(f"[FAIL] No import batch {', '.join(map(str, sorted(unknown)))}")
            return 1

        in_batches = select(LeadSourceRecord.lead_id).where(
            LeadSourceRecord.import_batch_id.in_(chosen)
        )
        elsewhere = select(LeadSourceRecord.lead_id).where(
            (LeadSourceRecord.import_batch_id.is_(None))
            | (LeadSourceRecord.import_batch_id.not_in(chosen))
        )
        ids = set(
            session.scalars(
                select(Lead.id).where(Lead.id.in_(in_batches), Lead.id.not_in(elsewhere))
            )
        ) if chosen else set()  # fmt: skip
        kept_elsewhere = session.scalar(
            select(func.count(Lead.id)).where(Lead.id.in_(in_batches), Lead.id.in_(elsewhere))
        ) if chosen else 0  # fmt: skip
        if args.include_test:
            tests = select(Lead.id).where(Lead.lead_source == console_leads.TEST_SOURCE)
            ids |= set(session.scalars(tests))
        if args.all_leads:
            ids = set(session.scalars(select(Lead.id)))
            kept_elsewhere = 0
        total = session.scalar(select(func.count(Lead.id)))
        print(f"Leads to remove: {len(ids)} of {total}")
        if kept_elsewhere:
            print(f"Kept (also from the CRM or another batch): {kept_elsewhere}")
        id_list = list(ids)
        for label, model in (
            ("conversations", Conversation),
            ("messages", Message),
            ("sends (touchpoints)", Touchpoint),
            ("answers", QualificationAnswer),
            ("AI analyses", AiAnalysis),
            ("score history", ScoreHistory),
            ("consents", ConsentRecord),
            ("CRM notes", CrmHistory),
            ("assignments", Assignment),
            ("outcomes", Disposition),
            ("callbacks", Callback),
            ("campaign enrolments", CampaignEnrollment),
            ("source records", LeadSourceRecord),
        ):
            n = 0
            if id_list:
                query = select(func.count()).select_from(model).where(model.lead_id.in_(id_list))
                n = session.scalar(query)
            print(f"  {label:<22} {n}")
        print(f"Import batch records to remove: {len(chosen)}")
        inbox = session.scalar(select(func.count(WhatsAppWebhookEvent.id))) if args.all_leads else 0
        if args.all_leads:
            print(f"WhatsApp inbox events to remove: {inbox}")
        if not args.apply:
            print("\nPreview only: nothing was changed. Add --apply to delete.")
            return 0
        if not id_list and not chosen:
            print("Nothing to remove.")
            return 0
        if not args.no_backup_check:
            backup = _recent_backup()
            if backup is None:
                print("[FAIL] No backup in the last 2 hours: run scripts\\backup_db.ps1 first")
                return 1
            print(f"Backup: {backup.name}")
        word = "DELETE ALL" if args.all_leads else "DELETE"
        if not args.yes:
            answer = input(f"Type {word} to remove {len(id_list)} leads permanently: ")
            if answer.strip() != word:
                print("Cancelled: nothing was changed.")
                return 1
        unmerged = session.execute(
            update(Lead)
            .where(Lead.merged_into_lead_id.in_(id_list), Lead.id.not_in(id_list))
            .values(merged_into_lead_id=None)
        ).rowcount if id_list else 0  # fmt: skip
        removed = 0
        if id_list:
            removed = session.execute(delete(Lead).where(Lead.id.in_(id_list))).rowcount
        session.execute(delete(ImportBatch).where(ImportBatch.id.in_(chosen)))
        if args.all_leads:
            session.execute(delete(WhatsAppWebhookEvent))
        audit(session, "lead", "sample-data", "bulk_delete", None,
              after={"leads": removed, "batches": chosen, "test_leads": args.include_test,
                     "all_leads": args.all_leads, "inbox_events": inbox,
                     "unmerged": unmerged})  # fmt: skip
    print(f"[OK] Removed {removed} leads and {len(chosen)} import batch record(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
