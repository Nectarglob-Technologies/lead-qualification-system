"""Public pages behind the links in our emails (no login: the signed link is the key).

    GET  /e/c/{token}   click: recorded (link checkers and clicks in the first minute are not
                        counted), then redirect to the target saved with the email
    GET  /e/o/{token}   open pixel: recorded, never scored (email apps load it by themselves)
    GET  /e/u/{token}   unsubscribe page with a Confirm button. Opening it changes NOTHING:
                        email services open links by themselves to check them
    POST /e/u/{token}   Confirm pressed: email consent withdrawn (email only)

These pages work even when EMAIL_ENABLED is false, so an unsubscribe link in an email that
was already sent always works.
"""

from __future__ import annotations

import base64
import html

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.api.deps import SessionDep
from app.core.errors import NotFoundError
from app.services import email_service as service

router = APIRouter(prefix="/e", tags=["Email links (public)"], include_in_schema=False)
PIXEL = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
NO_INDEX = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store"}


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
body{{font-family:Arial,Helvetica,sans-serif;background:#f5f5f5;margin:0;
padding:40px 16px;color:#222}}
main{{max-width:480px;margin:0 auto;background:#fff;border-radius:8px;padding:28px;
box-shadow:0 1px 3px rgba(0,0,0,.1)}}
h1{{font-size:20px;margin-top:0}} p{{line-height:1.5}}
button{{background:#b3261e;color:#fff;border:0;border-radius:6px;padding:10px 18px;
font-size:15px;cursor:pointer}}
</style></head><body><main>{body}</main></body></html>"""
    return HTMLResponse(page, status_code=status, headers=NO_INDEX)


def _invalid() -> HTMLResponse:
    return _page(
        "Link not valid",
        "<h1>This link is not valid</h1><p>It may have been copied incompletely.</p>",
        404,
    )


@router.get("/c/{token}")
def click(token: str, request: Request, session: SessionDep):
    settings = request.app.state.settings
    try:
        target = service.record_click(
            session, token, settings=settings, user_agent=request.headers.get("user-agent")
        )
    except NotFoundError:
        return _invalid()
    session.commit()
    return RedirectResponse(target, status_code=302, headers=NO_INDEX)


@router.get("/o/{token}")
def open_pixel(token: str, request: Request, session: SessionDep):
    try:
        service.record_open(session, token, settings=request.app.state.settings)
        session.commit()
    except Exception:  # noqa: BLE001 - a pixel must never show an error
        session.rollback()
    return Response(PIXEL, media_type="image/gif", headers=NO_INDEX)


@router.get("/u/{token}")
def unsubscribe_page(token: str, request: Request, session: SessionDep):
    try:
        view = service.unsubscribe_view(session, token, settings=request.app.state.settings)
    except NotFoundError:
        return _invalid()
    if view.already:
        return _page(
            "Unsubscribed",
            f"<h1>You are unsubscribed</h1><p>{html.escape(view.masked_email)} will not receive "
            "these emails any more.</p>",
        )
    return _page(
        "Unsubscribe",
        f"<h1>Unsubscribe from these emails?</h1><p>We will stop emailing "
        f"<strong>{html.escape(view.masked_email)}</strong> about your enquiry. Messages on "
        "other channels are not changed.</p>"
        f'<form method="post" action="/e/u/{html.escape(token, quote=True)}">'
        '<button type="submit">Confirm unsubscribe</button></form>',
    )


@router.post("/u/{token}")
def unsubscribe_confirm(token: str, request: Request, session: SessionDep):
    try:
        view = service.confirm_unsubscribe(session, token, settings=request.app.state.settings)
    except NotFoundError:
        return _invalid()
    session.commit()
    return _page(
        "Unsubscribed",
        f"<h1>You are unsubscribed</h1><p>{html.escape(view.masked_email)} will not receive "
        "these emails any more.</p>",
    )
