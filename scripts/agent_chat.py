"""Chat with the conversation agent as a test lead, in the terminal (Step 17a).

Run with:  scripts\\agent_chat.ps1 --lead CRM1001
           scripts\\agent_chat.ps1 --lead CRM1001 --restart        (close the open chat first)
           scripts\\agent_chat.ps1 --lead CRM1001 --say "yes" --say "B.Com 2019, 64%"
           scripts\\agent_chat.ps1 --lead CRM1001 --no-ai          (rules only)

--lead takes a CRM lead id or the lead's UUID. Everything is saved like a real conversation
(messages, answers, eligibility, lead status), so use test leads. Opting out ("stop") really
puts the lead's phone and email on the suppression list.

While chatting:  type the student's message, or a number to tap a quick reply.
                 /state   what the agent remembers     /answers  the lead's current answers
                 /quit    leave (the conversation stays open)
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def show_replies(replies) -> list[str]:
    quick: list[str] = []
    for message in replies:
        print(f"\n  AGENT: {message.content}")
        quick = list((message.payload or {}).get("quick_replies") or [])
        for source in (message.payload or {}).get("sources") or []:
            print(f"         source: {source.get('title')} (passage {source.get('chunk_id')})")
        for number, text in enumerate(quick, start=1):
            print(f"         [{number}] {text}")
    return quick


def show_detail(detail: dict) -> None:
    parts = []
    if detail.get("signal"):
        parts.append(f"signal={detail['signal']}")
    for answer in detail.get("answers") or []:
        value = answer.get("option") or answer.get("number") or answer.get("text")
        parts.append(f"{answer['data_point']}={value} ({answer['how']}, {answer['confidence']})")
    if detail.get("ai") not in (None, "not_needed"):
        parts.append(f"ai={detail['ai']}")
    if detail.get("objection"):
        parts.append(f"objection={detail['objection']}")
    knowledge = detail.get("knowledge")
    if knowledge:
        parts.append(f"knowledge={knowledge['status']}")
        if knowledge.get("reason") and knowledge["status"] != "answered":
            parts.append(f"why={knowledge['reason']}")
    if detail.get("eligibility"):
        parts.append(f"eligibility={detail['eligibility']}")
    for action in detail.get("actions") or []:
        parts.append(f"action={action['kind']}")
    parts.append(f"stage={detail.get('stage')}")
    print("         (" + "; ".join(parts) + ")")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agent_chat", description=__doc__.splitlines()[0])
    parser.add_argument("--lead", required=True, help="CRM lead id or lead UUID")
    parser.add_argument("--channel", default="webchat", choices=["webchat", "whatsapp", "sms"])
    parser.add_argument("--restart", action="store_true", help="close the open conversation")
    parser.add_argument("--no-ai", action="store_true", help="rules only, no AI calls")
    parser.add_argument("--say", action="append", help="send these messages, then stop")
    args = parser.parse_args(argv)

    from sqlalchemy import select

    from app.ai.gateway import build_gateway
    from app.core.config import get_settings
    from app.core.errors import AppError
    from app.core.logging import setup_logging
    from app.db.session import get_sessionmaker
    from app.models import Conversation, Lead
    from app.services import conversation_service as service
    from app.services.audit import record_audit
    from app.services.conversation_service import load_known

    settings = get_settings()
    setup_logging(settings)
    gateway = None
    if not args.no_ai and settings.ai_provider != "fake":
        gateway = build_gateway(settings)
    session = get_sessionmaker()()
    try:
        try:
            lead_id = uuid.UUID(args.lead)
        except ValueError:
            lead_id = session.scalar(select(Lead.id).where(Lead.crm_lead_id == args.lead))
            if lead_id is None:
                print(f"[FAIL] No lead with CRM id {args.lead}")
                return 1
        if args.restart:
            for conversation in session.scalars(
                select(Conversation).where(
                    Conversation.lead_id == lead_id,
                    Conversation.channel == args.channel,
                    Conversation.status == "open",
                )
            ):
                conversation.status = "closed"
                record_audit(session, entity="conversation", entity_id=conversation.id,
                             action="close", actor_type="system",
                             after={"reason": "restarted from agent_chat"})  # fmt: skip
            session.commit()

        started = service.start(session, lead_id, settings=settings, channel=args.channel)
        session.commit()
        lead = session.get(Lead, lead_id)
        print(
            f"Conversation {started.conversation.id} with {lead.full_name or lead.crm_lead_id} "
            f"({lead.programme_code or 'no programme'}) - AI: "
            f"{'on' if gateway else 'off (rules only)'}"
        )
        if started.created:
            quick = show_replies(started.replies)
        else:
            print("(continuing the open conversation; --restart starts a new one)")
            messages = service.messages_of(session, started.conversation.id)
            quick = show_replies([m for m in messages if m.sender == "agent"][-1:])

        scripted = list(args.say or [])
        while True:
            if args.say is not None:
                if not scripted:
                    break
                text = scripted.pop(0)
                print(f"\nSTUDENT: {text}")
            else:
                try:
                    text = input("\nSTUDENT: ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    break
            if not text:
                continue
            if text == "/quit":
                break
            if text == "/state":
                session.refresh(started.conversation)
                print(json.dumps(started.conversation.agent_state, indent=2, default=str))
                continue
            if text == "/answers":
                for code, known in sorted(load_known(session, lead_id).items()):
                    value = known.option_code or known.number or known.text
                    print(f"  {code:<26} {value}  ({known.source})")
                continue
            quick_reply = None
            if text.isdigit() and 1 <= int(text) <= len(quick):
                quick_reply = quick[int(text) - 1]
                print(f"         -> {quick_reply}")
            try:
                outcome = service.post_message(
                    session,
                    started.conversation.id,
                    None if quick_reply else text,
                    quick_reply=quick_reply,
                    settings=settings,
                    gateway=gateway,
                )
                session.commit()
            except AppError as error:
                session.rollback()
                print(f"[FAIL] {error}")
                continue
            show_detail(outcome.detail)
            quick = show_replies(outcome.replies)
            if not outcome.replies and outcome.conversation.status == "closed":
                print("  (conversation closed: the agent does not reply)")
        return 0
    except AppError as error:
        session.rollback()
        print(f"[FAIL] {error}")
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
