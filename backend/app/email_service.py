"""Generic SMTP email service with background delivery for invites and password resets."""

import asyncio
import html
import logging
import smtplib
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

from bson import ObjectId

from app.config import get_settings
from app.safety import mask_email

logger = logging.getLogger("tamam.email")


def is_smtp_configured() -> bool:
    """Return True when SMTP_HOST is set."""
    return bool(get_settings().smtp_host.strip())


def build_accept_invite_url(token: str) -> str:
    """Build the frontend /accept-invite?token=... URL from APP_BASE_URL."""
    base = get_settings().app_base_url.strip().rstrip("/") or "http://localhost:5173"
    return f"{base}/accept-invite?token={token}"


def build_portal_login_url(hotel_slug: str | None = None) -> str:
    """Build the portal login URL from APP_BASE_URL."""
    base = get_settings().app_base_url.strip().rstrip("/") or "http://localhost:5173"
    return f"{base}/h/{hotel_slug}/login" if hotel_slug else f"{base}/login"


def _send_smtp_sync(to_email: str, subject: str, text_body: str, html_body: str) -> None:
    """Blocking SMTP send executed in a worker thread."""
    settings = get_settings()
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.mail_from.strip() or settings.smtp_user.strip() or "no-reply@tamam.hotel"
    msg["To"] = to_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    host = settings.smtp_host.strip()
    port = int(settings.smtp_port or 587)
    user = settings.smtp_user.strip()
    password = settings.smtp_password

    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=15) as server:
            if user and password:
                server.login(user, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            if user and password:
                server.login(user, password)
            server.send_message(msg)


async def _deliver_and_record(
    *,
    user_id: str,
    hotel_id: str | None,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str,
    audit_action: str = "invite.sent",
) -> None:
    """Send email in a thread, update user's email_status, and write an audit event."""
    from app.db import db_manager
    from app.platform import record_platform_audit
    from app.task_service import record_audit_event
    from app.tenant import tenant_db

    raw_db = db_manager.get_database()
    masked = mask_email(to_email)
    status_val = "sent"
    err_msg: str | None = None

    try:
        await asyncio.to_thread(_send_smtp_sync, to_email, subject, text_body, html_body)
    except Exception as exc:
        status_val = "failed"
        err_msg = str(exc)
        logger.warning("SMTP delivery failed for %s: %s", masked, exc)

    try:
        await raw_db["users"].update_one(
            {"_id": ObjectId(user_id)},
            {
                "$set": {
                    "email_status": status_val,
                    "email_error": err_msg,
                    "email_updated_at": datetime.now(UTC),
                }
            },
        )
        if status_val == "sent":
            if hotel_id:
                await record_audit_event(
                    tenant_db(raw_db, hotel_id),
                    actor_id="system",
                    actor_role="system",
                    actor_type="system",
                    action=audit_action,
                    task_id=user_id,
                    note=f"Sent email to {masked}",
                )
            else:
                await record_platform_audit(
                    raw_db,
                    actor_id="system",
                    actor_email="system",
                    action=audit_action,
                    note=f"Sent email to {masked}",
                )
    except Exception:
        logger.exception("Failed updating email delivery status for %s", masked)


def queue_invite_email(
    *,
    user_id: str,
    hotel_id: str | None,
    hotel_name: str,
    hotel_slug: str | None,
    role: str,
    to_email: str,
    recipient_name: str,
    token: str,
    expires_hours: int = 48,
    purpose: str = "invite",
) -> str:
    """Schedule invite or reset email in background; returns 'queued' or 'not_configured'."""
    if not is_smtp_configured():
        return "not_configured"

    accept_url = build_accept_invite_url(token)
    portal_url = build_portal_login_url(hotel_slug)
    is_reset = purpose == "reset"
    safe_hotel = html.escape(hotel_name)
    safe_name = html.escape(recipient_name or "there")
    safe_role = html.escape(role.replace("_", " ").title())
    safe_email = html.escape(to_email)
    safe_accept = html.escape(accept_url, quote=True)
    safe_portal = html.escape(portal_url, quote=True)

    subject = (
        f"Reset your Tamam password — {hotel_name}"
        if is_reset
        else f"You're invited to {hotel_name} on Tamam"
    )
    staff_tip = (
        "\nTip: After setting your password, open the Staff portal on your phone and tap 'Add to Home Screen' to install the Tamam Staff app.\n"
        if role == "staff" and not is_reset
        else ""
    )
    staff_tip_html = (
        "<tr><td style='padding:0 32px 24px;'>"
        "<div style='background:#F8FAFC;border-left:3px solid #C9A24B;border-radius:8px;padding:12px 14px;"
        "font-size:13px;line-height:1.5;color:#475569;'>"
        "<strong style='color:#0B1426;'>Mobile Tip:</strong> After setting your password, open the Staff portal on your phone and tap "
        "<strong>Add to Home Screen</strong> to install the Tamam Staff app."
        "</div></td></tr>"
        if role == "staff" and not is_reset
        else ""
    )
    heading = "Reset your password" if is_reset else f"Welcome to {safe_hotel}"
    eyebrow = "PASSWORD RESET" if is_reset else "TEAM INVITATION"
    cta_label = "Reset Password" if is_reset else "Set Your Password"
    intro = (
        f"Hi {safe_name}, we received a request to reset the password for your <strong>{safe_hotel}</strong> account."
        if is_reset
        else f"Hi {safe_name}, you have been invited to join <strong>{safe_hotel}</strong> on Tamam."
    )

    text_body = (
        f"{heading}\n\n"
        f"Hotel: {hotel_name}\n"
        f"Role: {role}\n"
        f"Login email: {to_email}\n\n"
        f"Set your password (expires in {expires_hours} hours):\n{accept_url}\n\n"
        f"Portal link: {portal_url}\n"
        f"{staff_tip}"
    )
    html_body = (
        "<!DOCTYPE html><html><body style='margin:0;padding:0;background:#F4F1EA;font-family:-apple-system,BlinkMacSystemFont,\"Segoe UI\",Roboto,Helvetica,Arial,sans-serif;color:#0F172A;'>"
        "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' style='background:#F4F1EA;padding:36px 16px;'>"
        "<tr><td align='center'>"
        "<table role='presentation' width='580' cellspacing='0' cellpadding='0' style='max-width:580px;width:100%;background:#FFFFFF;border:1px solid #E2DCCB;border-radius:16px;overflow:hidden;'>"
        "<tr><td style='background:#0B1426;padding:24px 32px;border-bottom:2px solid #C9A24B;'>"
        "<table role='presentation' width='100%' cellspacing='0' cellpadding='0'><tr>"
        "<td><span style='font-family:Georgia,\"Times New Roman\",serif;font-size:24px;font-weight:700;color:#FAF8F4;letter-spacing:0.3px;'>Tamam</span>"
        " <span style='font-size:15px;color:#E4CB8A;margin-left:6px;'>تمام</span></td>"
        f"<td align='right' style='font-size:11px;font-weight:600;letter-spacing:1.6px;color:#E4CB8A;'>{eyebrow}</td>"
        "</tr></table></td></tr>"
        "<tr><td style='padding:32px 32px 16px;'>"
        f"<h1 style='margin:0 0 10px;font-family:Georgia,\"Times New Roman\",serif;font-size:26px;line-height:1.25;color:#0B1426;'>{heading}</h1>"
        f"<p style='margin:0;font-size:15px;line-height:1.6;color:#334155;'>{intro}</p>"
        "</td></tr>"
        "<tr><td style='padding:8px 32px 24px;'>"
        "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' style='background:#FAF8F4;border:1px solid #EAE3D2;border-radius:12px;'>"
        "<tr><td style='padding:16px 20px;'>"
        "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' style='font-size:13px;'>"
        f"<tr><td style='padding:5px 0;color:#64748B;width:110px;'>Property</td><td style='padding:5px 0;font-weight:600;color:#0B1426;'>{safe_hotel}</td></tr>"
        f"<tr><td style='padding:5px 0;color:#64748B;'>Role</td><td style='padding:5px 0;'><span style='display:inline-block;background:#0B1426;color:#E4CB8A;font-size:11px;font-weight:600;padding:3px 10px;border-radius:999px;text-transform:uppercase;letter-spacing:0.6px;'>{safe_role}</span></td></tr>"
        f"<tr><td style='padding:5px 0;color:#64748B;'>Login Email</td><td style='padding:5px 0;font-weight:600;color:#0B1426;'>{safe_email}</td></tr>"
        "</table></td></tr></table></td></tr>"
        "<tr><td align='center' style='padding:0 32px 24px;'>"
        f"<a href='{safe_accept}' style='display:inline-block;background:#C9A24B;color:#0B1426;font-size:15px;font-weight:700;text-decoration:none;padding:14px 30px;border-radius:10px;'>{cta_label}</a>"
        "</td></tr>"
        f"{staff_tip_html}"
        "<tr><td style='padding:18px 32px;background:#FAF8F4;border-top:1px solid #EAE3D2;font-size:12px;line-height:1.6;color:#64748B;'>"
        f"<div>This single-use link expires in <strong style='color:#0B1426;'>{expires_hours} hours</strong>.</div>"
        f"<div style='margin-top:4px;'>Portal: <a href='{safe_portal}' style='color:#0B1426;font-weight:600;text-decoration:underline;'>{safe_portal}</a></div>"
        f"<div style='margin-top:8px;font-size:11px;color:#94A3B8;word-break:break-all;'>If the button doesn&apos;t work, paste this link into your browser: {safe_accept}</div>"
        "</td></tr>"
        "</table>"
        "</td></tr></table></body></html>"
    )

    asyncio.create_task(
        _deliver_and_record(
            user_id=user_id,
            hotel_id=hotel_id,
            to_email=to_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            audit_action="password.reset" if is_reset else "invite.sent",
        )
    )
    return "queued"
