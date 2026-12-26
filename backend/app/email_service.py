"""Generic SMTP email service with background delivery for invites and password resets."""

import asyncio
import html
import logging
import smtplib
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bson import ObjectId

from app.config import get_settings
from app.safety import mask_email
from app.tenant import TenantDatabase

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


def _send_smtp_sync(
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str,
    *,
    from_name: str | None = None,
    ics_bytes: bytes | None = None,
) -> None:
    """Blocking SMTP send executed in a worker thread."""
    settings = get_settings()
    msg = EmailMessage()
    msg["Subject"] = subject
    from_addr = settings.mail_from.strip() or settings.smtp_user.strip() or "no-reply@tamam.hotel"
    msg["From"] = (
        formataddr((from_name.strip(), from_addr)) if from_name and from_name.strip() else from_addr
    )
    msg["To"] = to_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    if ics_bytes:
        msg.add_attachment(
            ics_bytes,
            maintype="text",
            subtype="calendar",
            filename="booking.ics",
        )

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
        (
            "\n"
            "Tip: After setting your password, open the Staff portal on your phone and tap "
            "'Add to Home Screen' to install the Tamam Staff app.\n"
        )
        if role == "staff" and not is_reset
        else ""
    )
    staff_tip_html = (
        (
            "<tr><td style='padding:0 32px 24px;'><div "
            "style='background:#F8FAFC;border-left:3px solid "
            "#C9A24B;border-radius:8px;padding:12px "
            "14px;font-size:13px;line-height:1.5;color:#475569;'><strong "
            "style='color:#0B1426;'>Mobile Tip:</strong> After setting your password, open "
            "the Staff portal on your phone and tap <strong>Add to Home Screen</strong> to "
            "install the Tamam Staff app.</div></td></tr>"
        )
        if role == "staff" and not is_reset
        else ""
    )
    heading = "Reset your password" if is_reset else f"Welcome to {safe_hotel}"
    eyebrow = "PASSWORD RESET" if is_reset else "TEAM INVITATION"
    cta_label = "Reset Password" if is_reset else "Set Your Password"
    intro = (
        (
            "Hi "
            f"{safe_name}"
            ", we received a request to reset the password for your <strong>"
            f"{safe_hotel}"
            "</strong> account."
        )
        if is_reset
        else (
            f"Hi {safe_name}, you have been invited to join <strong>{safe_hotel}</strong> on Tamam."
        )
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
        "<!DOCTYPE html><html><body "
        "style='margin:0;padding:0;background:#F4F1EA;font-family:-apple-syste"
        'm,BlinkMacSystemFont,"Segoe '
        "UI\",Roboto,Helvetica,Arial,sans-serif;color:#0F172A;'><table "
        "role='presentation' width='100%' cellspacing='0' cellpadding='0' "
        "style='background:#F4F1EA;padding:36px 16px;'><tr><td align='center'><table "
        "role='presentation' width='580' cellspacing='0' cellpadding='0' "
        "style='max-width:580px;width:100%;background:#FFFFFF;border:1px solid "
        "#E2DCCB;border-radius:16px;overflow:hidden;'><tr><td "
        "style='background:#0B1426;padding:24px 32px;border-bottom:2px solid "
        "#C9A24B;'><table role='presentation' width='100%' cellspacing='0' "
        "cellpadding='0'><tr><td><span style='font-family:Georgia,\"Times New "
        'Roman",serif;font-size:24px;font-weight:700;color:#FAF8F4;letter-spac'
        "ing:0.3px;'>Tamam</span> <span "
        "style='font-size:15px;color:#E4CB8A;margin-left:6px;'>تمام</span></td><td "
        "align='right' "
        "style='font-size:11px;font-weight:600;letter-spacing:1.6px;color:#E4CB8A;'>"
        f"{eyebrow}"
        "</td></tr></table></td></tr><tr><td style='padding:32px 32px 16px;'><h1 "
        "style='margin:0 0 10px;font-family:Georgia,\"Times New "
        "Roman\",serif;font-size:26px;line-height:1.25;color:#0B1426;'>"
        f"{heading}"
        "</h1><p style='margin:0;font-size:15px;line-height:1.6;color:#334155;'>"
        f"{intro}"
        "</p></td></tr><tr><td style='padding:8px 32px 24px;'><table "
        "role='presentation' width='100%' cellspacing='0' cellpadding='0' "
        "style='background:#FAF8F4;border:1px solid "
        "#EAE3D2;border-radius:12px;'><tr><td style='padding:16px 20px;'><table "
        "role='presentation' width='100%' cellspacing='0' cellpadding='0' "
        "style='font-size:13px;'><tr><td style='padding:5px "
        "0;color:#64748B;width:110px;'>Property</td><td style='padding:5px "
        "0;font-weight:600;color:#0B1426;'>"
        f"{safe_hotel}"
        "</td></tr><tr><td style='padding:5px 0;color:#64748B;'>Role</td><td "
        "style='padding:5px 0;'><span "
        "style='display:inline-block;background:#0B1426;color:#E4CB8A;font-siz"
        "e:11px;font-weight:600;padding:3px "
        "10px;border-radius:999px;text-transform:uppercase;letter-spacing:0.6px;'>"
        f"{safe_role}"
        "</span></td></tr><tr><td style='padding:5px 0;color:#64748B;'>Login "
        "Email</td><td style='padding:5px 0;font-weight:600;color:#0B1426;'>"
        f"{safe_email}"
        "</td></tr></table></td></tr></table></td></tr><tr><td align='center' "
        "style='padding:0 32px 24px;'><a href='"
        f"{safe_accept}"
        "' style='display:inline-block;background:#C9A24B;color:#0B1426;font-s"
        "ize:15px;font-weight:700;text-decoration:none;padding:14px "
        "30px;border-radius:10px;'>"
        f"{cta_label}"
        "</a></td></tr>"
        f"{staff_tip_html}"
        "<tr><td style='padding:18px 32px;background:#FAF8F4;border-top:1px solid "
        "#EAE3D2;font-size:12px;line-height:1.6;color:#64748B;'><div>This single-use "
        "link expires in <strong style='color:#0B1426;'>"
        f"{expires_hours}"
        " hours</strong>.</div><div style='margin-top:4px;'>Portal: <a href='"
        f"{safe_portal}"
        "' style='color:#0B1426;font-weight:600;text-decoration:underline;'>"
        f"{safe_portal}"
        "</a></div><div "
        "style='margin-top:8px;font-size:11px;color:#94A3B8;word-break:break-all;'>If "
        "the button doesn&apos;t work, paste this link into your browser: "
        f"{safe_accept}"
        "</div></td></tr></table></td></tr></table></body></html>"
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


# ── B4 Booking Emails, .ics Calendar & Email Events ─────────────────────────


_EMAIL_COPY: dict[str, dict[str, dict[str, str]]] = {
    "en": {
        "booking_confirmed": {
            "subject": "{hotel} — Booking Confirmed ({code})",
            "heading": "Your stay is confirmed",
            ("intro"): (
                "Thank you, {name}. Your payment has been verified and your room is confirmed."
            ),
            "manage_btn": "Manage booking",
            "stay_btn": "Your stay",
        },
        "cancellation_confirmed": {
            "subject": "{hotel} — Booking Cancelled ({code})",
            "heading": "Your booking has been cancelled",
            "intro": "Your reservation {code} has been cancelled. {refund_line}",
            "manage_btn": "View booking",
            "stay_btn": "Your stay",
        },
        "refund_processed": {
            "subject": "{hotel} — Refund Processed ({code})",
            "heading": "Your refund has been initiated",
            ("intro"): (
                "We have processed a refund of {refund_str} for booking {code} (Ref: "
                "{ref}). Funds typically appear within 5–7 business days."
            ),
            "manage_btn": "View booking",
            "stay_btn": "Your stay",
        },
        "pre_arrival_reminder": {
            "subject": "{hotel} — Pre-Arrival Reminder ({code})",
            "heading": "We look forward to welcoming you tomorrow",
            ("intro"): (
                "Your check-in at {hotel} is coming up on {check_in}. Use Your stay below "
                "to message our concierge before arrival."
            ),
            "manage_btn": "Manage booking",
            "stay_btn": "Your stay",
        },
        "payment_link": {
            "subject": "{hotel} — Complete Your Room Hold ({code})",
            "heading": "Your room hold payment link",
            ("intro"): (
                "Hi {name}, your room is held at {hotel}. Complete payment using the link "
                "below before your hold expires."
            ),
            "manage_btn": "Complete payment",
            "stay_btn": "Your stay",
        },
    },
    "ar": {
        "booking_confirmed": {
            "subject": "{hotel} — تم تأكيد الحجز ({code})",
            "heading": "تم تأكيد إقامتك",
            "intro": "شكراً لك يا {name}. تم التحقق من الدفع وتأكيد غرفتك.",
            "manage_btn": "إدارة الحجز",
            "stay_btn": "إقامتك",
        },
        "cancellation_confirmed": {
            "subject": "{hotel} — تم إلغاء الحجز ({code})",
            "heading": "تم إلغاء حجزك",
            "intro": "تم إلغاء الحجز {code}. {refund_line}",
            "manage_btn": "عرض الحجز",
            "stay_btn": "إقامتك",
        },
        "refund_processed": {
            "subject": "{hotel} — تم استرداد المبلغ ({code})",
            "heading": "تم بدء استرداد المبلغ",
            ("intro"): (
                "تمت معالجة استرداد {refund_str} للحجز {code} (المرجع: {ref}). يستغرق "
                "الوصول عادة 5–7 أيام عمل."
            ),
            "manage_btn": "عرض الحجز",
            "stay_btn": "إقامتك",
        },
        "pre_arrival_reminder": {
            "subject": "{hotel} — تذكير ما قبل الوصول ({code})",
            "heading": "نتطلع للترحيب بك غداً",
            ("intro"): (
                "موعد تسجيل الوصول في {hotel} هو {check_in}. استخدم رابط إقامتك للتواصل مع "
                "الكونسيرج قبل الوصول."
            ),
            "manage_btn": "إدارة الحجز",
            "stay_btn": "إقامتك",
        },
        "payment_link": {
            "subject": "{hotel} — إكمال دفع حجز الغرفة ({code})",
            "heading": "رابط الدفع لحجز غرفتك",
            ("intro"): (
                "مرحباً {name}، تم حجز غرفتك مؤقتاً في {hotel}. يرجى إتمام الدفع قبل انتهاء المهلة."
            ),
            "manage_btn": "إتمام الدفع",
            "stay_btn": "إقامتك",
        },
    },
    "hi": {
        "booking_confirmed": {
            "subject": "{hotel} — बुकिंग की पुष्टि ({code})",
            "heading": "आपका स्टे कन्फर्म हो गया है",
            "intro": "धन्यवाद, {name}। आपका भुगतान सत्यापित हो गया है और कमरा कन्फर्म है।",
            "manage_btn": "बुकिंग प्रबंधित करें",
            "stay_btn": "आपका स्टे",
        },
        "cancellation_confirmed": {
            "subject": "{hotel} — बुकिंग रद्द ({code})",
            "heading": "आपकी बुकिंग रद्द कर दी गई है",
            "intro": "आपकी बुकिंग {code} रद्द कर दी गई है। {refund_line}",
            "manage_btn": "बुकिंग देखें",
            "stay_btn": "आपका स्टे",
        },
        "refund_processed": {
            "subject": "{hotel} — रिफंड प्रोसेस किया गया ({code})",
            "heading": "आपका रिफंड शुरू कर दिया गया है",
            ("intro"): (
                "बुकिंग {code} के लिए {refund_str} का रिफंड प्रोसेस किया गया है (संदर्भ: "
                "{ref})। राशि 5–7 कार्य दिवसों में प्राप्त होती है।"
            ),
            "manage_btn": "बुकिंग देखें",
            "stay_btn": "आपका स्टे",
        },
        "pre_arrival_reminder": {
            "subject": "{hotel} — आगमन पूर्व रिमाइंडर ({code})",
            "heading": "हम कल आपका स्वागत करने के लिए उत्साहित हैं",
            ("intro"): (
                "{hotel} में आपका चेक-इन {check_in} को है। आगमन से पहले हमारे कंसीर्ज से "
                "जुड़ने के लिए नीचे दिए गए लिंक का उपयोग करें।"
            ),
            "manage_btn": "बुकिंग प्रबंधित करें",
            "stay_btn": "आपका स्टे",
        },
        "payment_link": {
            "subject": "{hotel} — रूम होल्ड भुगतान पूरा करें ({code})",
            "heading": "आपके रूम होल्ड का भुगतान लिंक",
            ("intro"): (
                "नमस्ते {name}, {hotel} में आपका कमरा अस्थायी रूप से रोका गया है। होल्ड "
                "समाप्त होने से पहले नीचे दिए गए लिंक से भुगतान पूरा करें।"
            ),
            "manage_btn": "भुगतान पूरा करें",
            "stay_btn": "आपका स्टे",
        },
    },
    "ru": {
        "booking_confirmed": {
            "subject": "{hotel} — Бронирование подтверждено ({code})",
            "heading": "Ваше проживание подтверждено",
            "intro": "Спасибо, {name}. Оплата подтверждена, ваш номер забронирован.",
            "manage_btn": "Управление бронью",
            "stay_btn": "Ваше проживание",
        },
        "cancellation_confirmed": {
            "subject": "{hotel} — Бронирование отменено ({code})",
            "heading": "Ваше бронирование отменено",
            "intro": "Бронирование {code} отменено. {refund_line}",
            "manage_btn": "Посмотреть бронь",
            "stay_btn": "Ваше проживание",
        },
        "refund_processed": {
            "subject": "{hotel} — Возврат оформлен ({code})",
            "heading": "Возврат средств инициирован",
            ("intro"): (
                "Оформлен возврат {refund_str} по бронированию {code} (Ref: {ref}). "
                "Зачисление обычно занимает 5–7 рабочих дней."
            ),
            "manage_btn": "Посмотреть бронь",
            "stay_btn": "Ваше проживание",
        },
        "pre_arrival_reminder": {
            "subject": "{hotel} — Напоминание о заезде ({code})",
            "heading": "Ждём вас завтра",
            ("intro"): (
                "Ваш заезд в {hotel} состоится {check_in}. Откройте раздел «Ваше "
                "проживание», чтобы написать консьержу до приезда."
            ),
            "manage_btn": "Управление бронью",
            "stay_btn": "Ваше проживание",
        },
        "payment_link": {
            "subject": "{hotel} — Завершите оплату бронирования ({code})",
            "heading": "Ссылка на оплату удержанного номера",
            ("intro"): (
                "Здравствуйте, {name}. Ваш номер в {hotel} удержан. Пожалуйста, завершите "
                "оплату по ссылке ниже до истечения времени удержания."
            ),
            "manage_btn": "Перейти к оплате",
            "stay_btn": "Ваше проживание",
        },
    },
}


def format_hotel_dt(dt_or_iso: datetime | str | None, tz_name: str | None) -> str:
    """Format a UTC datetime/ISO string in the hotel's configured timezone."""
    if dt_or_iso is None:
        return "—"
    if isinstance(dt_or_iso, str):
        try:
            dt = datetime.fromisoformat(dt_or_iso)
        except ValueError:
            return dt_or_iso
    else:
        dt = dt_or_iso
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    tz_label = (tz_name or "Asia/Dubai").strip()
    try:
        tz = ZoneInfo(tz_label)
    except ZoneInfoNotFoundError:
        tz = UTC
        tz_label = "UTC"
    local_dt = dt.astimezone(tz)
    return f"{local_dt.strftime('%Y-%m-%d %H:%M')} ({tz_label})"


def build_ics_bytes(
    *,
    booking_code: str,
    hotel_name: str,
    hotel_address: str,
    room_type: str,
    check_in_date: str,
    check_out_date: str,
    check_in_time: str,
    check_out_time: str,
    manage_url: str,
) -> bytes:
    """Build an RFC 5545 .ics calendar invite for a confirmed booking."""
    ci_compact = check_in_date.replace("-", "")
    co_compact = check_out_date.replace("-", "")
    ci_hhmm = check_in_time.replace(":", "") + "00"
    co_hhmm = check_out_time.replace(":", "") + "00"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Tamam Hotel Operations//Booking//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{booking_code}@tamam.hotel",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{ci_compact}T{ci_hhmm}",
        f"DTEND:{co_compact}T{co_hhmm}",
        f"SUMMARY:{hotel_name} — {room_type} ({booking_code})",
        f"LOCATION:{hotel_address or hotel_name}",
        f"DESCRIPTION:Booking {booking_code} · Manage: {manage_url}",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


async def _deliver_booking_email_with_retries(
    *,
    hotel_id: str,
    event_id: ObjectId,
    to_email: str,
    from_name: str,
    subject: str,
    text_body: str,
    html_body: str,
    ics_bytes: bytes | None = None,
) -> None:
    """Deliver a booking email in the background with up to 3 attempts and record email_events."""
    from app.db import db_manager
    from app.tenant import tenant_db

    raw_db = db_manager.get_database()
    tdb = tenant_db(raw_db, hotel_id)
    masked = mask_email(to_email)

    last_err: str | None = None
    for attempt, delay in enumerate((0, 1, 3), start=1):
        if delay:
            await asyncio.sleep(delay)
        try:
            await asyncio.to_thread(
                _send_smtp_sync,
                to_email,
                subject,
                text_body,
                html_body,
                from_name=from_name,
                ics_bytes=ics_bytes,
            )
            await tdb["email_events"].update_one(
                {"_id": event_id},
                {
                    "$set": {
                        "status": "sent",
                        "error": None,
                        "attempts": attempt,
                        "updated_at": datetime.now(UTC),
                    }
                },
            )
            return
        except Exception as exc:
            last_err = str(exc)
            logger.warning("Booking email attempt %s failed for %s: %s", attempt, masked, exc)

    await tdb["email_events"].update_one(
        {"_id": event_id},
        {
            "$set": {
                "status": "failed",
                "error": last_err or "SMTP delivery failed",
                "attempts": 3,
                "updated_at": datetime.now(UTC),
            }
        },
    )


async def queue_booking_email(
    tdb: Any,
    *,
    booking_doc: dict[str, Any],
    email_type: str,
    hotel_name: str,
    hotel_address: str,
    hotel_phone: str,
    hotel_timezone: str,
    check_in_time: str,
    check_out_time: str,
    manage_url: str,
    stay_url: str | None = None,
    amount_paid_str: str | None = None,
    payment_ref: str | None = None,
    refund_amount_str: str | None = None,
    ics_bytes: bytes | None = None,
) -> str:
    """Queue a localized booking email into email_events and dispatch in the background."""
    lang = str(booking_doc.get("guest_language") or "en")
    if lang not in _EMAIL_COPY:
        lang = "en"
    tpl = _EMAIL_COPY[lang][email_type]
    code = str(booking_doc.get("code") or "")
    guest_name = str(booking_doc.get("guest_name") or "Guest")
    to_email = str(booking_doc.get("guest_email") or "")
    ci_str = (
        booking_doc["check_in"].date().isoformat()
        if isinstance(booking_doc.get("check_in"), datetime)
        else str(booking_doc.get("check_in") or "")
    )
    co_str = (
        booking_doc["check_out"].date().isoformat()
        if isinstance(booking_doc.get("check_out"), datetime)
        else str(booking_doc.get("check_out") or "")
    )
    nights = int(booking_doc.get("nights") or 1)
    guests_str = f"{int(booking_doc.get('adults') or 1)} adults" + (
        f", {int(booking_doc.get('children') or 0)} children"
        if int(booking_doc.get("children") or 0) > 0
        else ""
    )

    policy = booking_doc.get("policy_snapshot") or {}
    deadline_local = format_hotel_dt(policy.get("free_cancellation_deadline"), hotel_timezone)
    policy_text = str(policy.get("policy_text") or "")

    if refund_amount_str:
        refund_line = (
            "Refund of "
            f"{refund_amount_str}"
            " has been initiated (typically arrives in 5–7 business days)."
        )
    else:
        refund_line = "No refund applies per the hotel's cancellation policy."

    subject = tpl["subject"].format(hotel=hotel_name, code=code)
    heading = tpl["heading"]
    intro = tpl["intro"].format(
        name=guest_name,
        code=code,
        hotel=hotel_name,
        check_in=f"{ci_str} {check_in_time} ({hotel_timezone})",
        refund_line=refund_line,
        refund_str=refund_amount_str or "—",
        ref=payment_ref or "—",
    )

    safe_hotel = html.escape(hotel_name)
    safe_addr = html.escape(hotel_address or "—")
    safe_phone = html.escape(hotel_phone or "—")
    safe_manage = html.escape(manage_url, quote=True)
    safe_stay = html.escape(stay_url or "", quote=True)

    stay_btn_html = (
        (
            "<a href='"
            f"{safe_stay}"
            "' style='display:inline-block;margin-left:10px;background:#0B1426;col"
            "or:#E4CB8A;border:1px solid "
            "#C9A24B;font-size:14px;font-weight:700;text-decoration:none;padding:12px "
            "24px;border-radius:10px;'>"
            f"{tpl['stay_btn']}"
            "</a>"
        )
        if stay_url
        else ""
    )
    pay_row_html = (
        (
            "<tr><td style='padding:5px 0;color:#64748B;'>Amount paid</td><td "
            "style='padding:5px 0;font-weight:600;color:#0B1426;'>"
            f"{html.escape(amount_paid_str)}"
            " (Ref: "
            f"{html.escape(payment_ref or '—')}"
            ")</td></tr>"
        )
        if amount_paid_str
        else ""
    )
    html_body = (
        "<!doctype html><html><body "
        "style='margin:0;padding:0;background:#F6F3EC;font-family:-apple-syste"
        'm,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;color:#0B1426;\'><table '
        "role='presentation' width='100%' cellspacing='0' cellpadding='0' "
        "style='padding:28px 16px;'><tr><td align='center'><table role='presentation' "
        "width='100%' cellspacing='0' cellpadding='0' "
        "style='max-width:580px;background:#FFFFFF;border:1px solid "
        "#E5DEC9;border-radius:16px;overflow:hidden;'><tr><td "
        "style='background:#0B1426;padding:22px 28px;border-bottom:2px solid "
        "#C9A24B;'><span style='font-family:Georgia,\"Times New "
        "Roman\",serif;font-size:22px;font-weight:700;color:#FAF8F4;'>"
        f"{safe_hotel}"
        "</span></td></tr><tr><td style='padding:28px 28px 14px;'><h1 style='margin:0 "
        '0 8px;font-family:Georgia,"Times New Roman",serif;font-size:24px;color:#0B1426;\'>'
        f"{html.escape(heading)}"
        "</h1><p style='margin:0;font-size:14px;line-height:1.6;color:#334155;'>"
        f"{html.escape(intro)}"
        "</p></td></tr><tr><td style='padding:8px 28px 20px;'><table "
        "role='presentation' width='100%' cellspacing='0' cellpadding='0' "
        "style='background:#FAF8F4;border:1px solid "
        "#EAE3D2;border-radius:12px;padding:16px 20px;font-size:13px;'><tr><td "
        "style='padding:5px 0;color:#64748B;width:140px;'>Booking code</td><td "
        "style='padding:5px 0;font-weight:700;color:#0B1426;'>"
        f"{html.escape(code)}"
        "</td></tr><tr><td style='padding:5px 0;color:#64748B;'>Room type</td><td "
        "style='padding:5px 0;font-weight:600;color:#0B1426;'>"
        f"{html.escape(str(booking_doc.get('room_type') or ''))}"
        "</td></tr><tr><td style='padding:5px 0;color:#64748B;'>Dates</td><td "
        "style='padding:5px 0;color:#0B1426;'>"
        f"{ci_str}"
        " ("
        f"{check_in_time}"
        ") → "
        f"{co_str}"
        " ("
        f"{check_out_time}"
        ") · "
        f"{nights}"
        " nights</td></tr><tr><td style='padding:5px 0;color:#64748B;'>Guests</td><td "
        "style='padding:5px 0;color:#0B1426;'>"
        f"{html.escape(guests_str)}"
        "</td></tr>"
        f"{pay_row_html}"
        "<tr><td style='padding:5px 0;color:#64748B;'>Free cancel until</td><td "
        "style='padding:5px 0;color:#0B1426;'>"
        f"{html.escape(deadline_local)}"
        "</td></tr></table></td></tr><tr><td align='center' style='padding:0 28px "
        "24px;'><a href='"
        f"{safe_manage}"
        "' style='display:inline-block;background:#C9A24B;color:#0B1426;font-s"
        "ize:14px;font-weight:700;text-decoration:none;padding:12px "
        "24px;border-radius:10px;'>"
        f"{tpl['manage_btn']}"
        "</a>"
        f"{stay_btn_html}"
        "</td></tr><tr><td style='padding:16px 28px;background:#FAF8F4;border-top:1px "
        "solid #EAE3D2;font-size:12px;color:#64748B;'><div>"
        f"{html.escape(policy_text)}"
        "</div><div style='margin-top:6px;'>"
        f"{safe_hotel}"
        " · "
        f"{safe_addr}"
        " · "
        f"{safe_phone}"
        "</div></td></tr></table></td></tr></table></body></html>"
    )
    text_body = (
        f"{hotel_name} — {heading}\n\n"
        f"{intro}\n\n"
        f"Booking code: {code}\n"
        f"Room type: {booking_doc.get('room_type', '')}\n"
        f"Dates: {ci_str} ({check_in_time}) -> {co_str} ({check_out_time}) ({nights} nights)\n"
        f"Guests: {guests_str}\n"
        + (
            f"Amount paid: {amount_paid_str} (Ref: {payment_ref or '—'})\n"
            if amount_paid_str
            else ""
        )
        + f"Free cancellation deadline: {deadline_local}\n"
        f"Policy: {policy_text}\n\n"
        f"Manage booking: {manage_url}\n"
        + (f"Your stay: {stay_url}\n" if stay_url else "")
        + f"\n{hotel_name} · {hotel_address} · {hotel_phone}\n"
    )

    now = datetime.now(UTC)
    smtp_ready = is_smtp_configured()
    event_doc = {
        "booking_id": str(booking_doc["_id"]),
        "booking_code": code,
        "type": email_type,
        "status": "queued" if smtp_ready else "failed",
        "error": None if smtp_ready else "email not sent (SMTP not configured)",
        "recipient_masked": mask_email(to_email),
        "subject": subject,
        "attempts": 0,
        "created_at": now,
        "updated_at": now,
    }
    res = await tdb["email_events"].insert_one(event_doc)
    if not smtp_ready:
        return "not_configured"

    asyncio.create_task(
        _deliver_booking_email_with_retries(
            hotel_id=tdb.hotel_id,
            event_id=res.inserted_id,
            to_email=to_email,
            from_name=hotel_name,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            ics_bytes=ics_bytes,
        )
    )
    return "queued"


_TABLE_EMAIL_COPY: dict[str, dict[str, dict[str, str]]] = {
    "en": {
        "table_confirmed": {
            "subject": "{hotel} — Table confirmed ({code})",
            "heading": "Your table is confirmed",
            ("intro"): (
                "Dear {name}, your reservation at {restaurant} is confirmed for {date} at "
                "{time} ({party_size} guests)."
            ),
            "btn": "Manage reservation",
        },
        "table_requested": {
            "subject": "{hotel} — Table request received ({code})",
            "heading": "Table request received",
            ("intro"): (
                "Dear {name}, we have received your table request at {restaurant} for "
                "{date} at {time} ({party_size} guests). The restaurant will confirm shortly."
            ),
            "btn": "View request",
        },
        "table_declined": {
            "subject": "{hotel} — Table request update ({code})",
            "heading": "Table request could not be confirmed",
            ("intro"): (
                "Dear {name}, unfortunately {restaurant} could not confirm your request "
                "for {date} at {time}. {reason_line}"
            ),
            "btn": "View details",
        },
        "table_cancelled": {
            "subject": "{hotel} — Table reservation cancelled ({code})",
            "heading": "Table reservation cancelled",
            ("intro"): (
                "Dear {name}, your table reservation ({code}) at {restaurant} for {date} "
                "at {time} has been cancelled. {reason_line}"
            ),
            "btn": "View details",
        },
    },
    "ar": {
        "table_confirmed": {
            "subject": "{hotel} — تم تأكيد طاولتك ({code})",
            "heading": "تم تأكيد حجز الطاولة",
            ("intro"): (
                "عزيزي {name}، تم تأكيد حجزك في {restaurant} بتاريخ {date} الساعة {time} "
                "({party_size} ضيوف)."
            ),
            "btn": "إدارة الحجز",
        },
        "table_requested": {
            "subject": "{hotel} — تم استلام طلب الطاولة ({code})",
            "heading": "تم استلام طلب الطاولة",
            ("intro"): (
                "عزيزي {name}، تم استلام طلبك في {restaurant} بتاريخ {date} الساعة {time} "
                "({party_size} ضيوف). سيؤكد المطعم قريباً."
            ),
            "btn": "عرض الطلب",
        },
        "table_declined": {
            "subject": "{hotel} — تحديث طلب الطاولة ({code})",
            "heading": "تعذر تأكيد طلب الطاولة",
            ("intro"): (
                "عزيزي {name}، نعتذر عن عدم تمكن {restaurant} من تأكيد طلبك بتاريخ {date} "
                "الساعة {time}. {reason_line}"
            ),
            "btn": "عرض التفاصيل",
        },
        "table_cancelled": {
            "subject": "{hotel} — تم إلغاء حجز الطاولة ({code})",
            "heading": "تم إلغاء حجز الطاولة",
            ("intro"): (
                "عزيزي {name}، تم إلغاء حجز طاولتك ({code}) في {restaurant} بتاريخ {date} "
                "الساعة {time}. {reason_line}"
            ),
            "btn": "عرض التفاصيل",
        },
    },
    "hi": {
        "table_confirmed": {
            "subject": "{hotel} — टेबल कन्फर्म हो गई ({code})",
            "heading": "आपकी टेबल कन्फर्म हो गई है",
            ("intro"): (
                "प्रिय {name}, {restaurant} में {date} को {time} बजे ({party_size} मेहमान) "
                "आपकी बुकिंग कन्फर्म हो गई है।"
            ),
            "btn": "बुकिंग प्रबंधित करें",
        },
        "table_requested": {
            "subject": "{hotel} — टेबल अनुरोध प्राप्त ({code})",
            "heading": "टेबल अनुरोध प्राप्त हुआ",
            ("intro"): (
                "प्रिय {name}, {restaurant} में {date} को {time} बजे ({party_size} मेहमान) "
                "आपका अनुरोध प्राप्त हो गया है। रेस्तरां जल्द पुष्टि करेगा।"
            ),
            "btn": "अनुरोध देखें",
        },
        "table_declined": {
            "subject": "{hotel} — टेबल अनुरोध अपडेट ({code})",
            "heading": "टेबल अनुरोध कन्फर्म नहीं हो सका",
            ("intro"): (
                "प्रिय {name}, खेद है कि {restaurant} {date} को {time} बजे आपका अनुरोध "
                "कन्फर्म नहीं कर सका। {reason_line}"
            ),
            "btn": "विवरण देखें",
        },
        "table_cancelled": {
            "subject": "{hotel} — टेबल बुकिंग रद्द ({code})",
            "heading": "टेबल बुकिंग रद्द हो गई",
            ("intro"): (
                "प्रिय {name}, {restaurant} में {date} को {time} बजे आपकी टेबल बुकिंग "
                "({code}) रद्द कर दी गई है। {reason_line}"
            ),
            "btn": "विवरण देखें",
        },
    },
    "ru": {
        "table_confirmed": {
            "subject": "{hotel} — Столик подтверждён ({code})",
            "heading": "Ваш столик подтверждён",
            ("intro"): (
                "Уважаемый(ая) {name}, ваше бронирование в {restaurant} на {date} в {time} "
                "({party_size} гостей) подтверждено."
            ),
            "btn": "Управление бронью",
        },
        "table_requested": {
            "subject": "{hotel} — Запрос на столик получен ({code})",
            "heading": "Запрос на столик получен",
            ("intro"): (
                "Уважаемый(ая) {name}, мы получили ваш запрос в {restaurant} на {date} в "
                "{time} ({party_size} гостей). Ресторан скоро подтвердит."
            ),
            "btn": "Посмотреть запрос",
        },
        "table_declined": {
            "subject": "{hotel} — Обновление по запросу столика ({code})",
            "heading": "Запрос на столик отклонён",
            ("intro"): (
                "Уважаемый(ая) {name}, к сожалению, {restaurant} не смог подтвердить ваш "
                "запрос на {date} в {time}. {reason_line}"
            ),
            "btn": "Подробнее",
        },
        "table_cancelled": {
            "subject": "{hotel} — Бронирование столика отменено ({code})",
            "heading": "Бронирование столика отменено",
            ("intro"): (
                "Уважаемый(ая) {name}, ваше бронирование ({code}) в {restaurant} на {date} "
                "в {time} отменено. {reason_line}"
            ),
            "btn": "Подробнее",
        },
    },
}


async def queue_table_booking_email(
    tdb: Any,
    *,
    table_booking: dict[str, Any],
    hotel_doc: dict[str, Any],
    email_type: str,
    manage_url: str | None = None,
) -> str:
    """Queue a localized table booking email into email_events and dispatch in the background."""
    to_email = str(table_booking.get("guest_email") or "").strip()
    if not to_email:
        return "skipped"
    lang = str(table_booking.get("guest_language") or "en")
    if lang not in _TABLE_EMAIL_COPY:
        lang = "en"
    tpl = _TABLE_EMAIL_COPY[lang][email_type]
    hotel_name = str(hotel_doc.get("name") or "Hotel")
    hotel_address = str(hotel_doc.get("address") or "")
    hotel_phone = str(hotel_doc.get("phone") or "")
    code = str(table_booking.get("code") or "")
    restaurant_name = str(table_booking.get("restaurant_name") or "")
    date_str = str(table_booking.get("date") or "")
    time_str = str(table_booking.get("time") or "")
    party_size = int(table_booking.get("party_size") or 1)
    guest_name = str(table_booking.get("guest_name") or "Guest")
    reason = str(
        table_booking.get("decline_reason") or table_booking.get("cancel_reason") or ""
    ).strip()
    reason_line = f"Reason: {reason}" if reason else ""

    subject = tpl["subject"].format(hotel=hotel_name, code=code)
    heading = tpl["heading"]
    intro = tpl["intro"].format(
        name=guest_name,
        restaurant=restaurant_name,
        date=date_str,
        time=time_str,
        party_size=party_size,
        code=code,
        reason_line=reason_line,
    )

    btn_html = (
        (
            "<a href='"
            f"{html.escape(manage_url, quote=True)}"
            "' style='display:inline-block;background:#C9A24B;color:#0B1426;font-s"
            "ize:14px;font-weight:700;text-decoration:none;padding:12px "
            "24px;border-radius:10px;'>"
            f"{tpl['btn']}"
            "</a>"
        )
        if manage_url
        else ""
    )
    html_body = (
        (
            "<!doctype html><html><body "
            "style='margin:0;padding:0;background:#F6F3EC;font-family:-apple-syste"
            'm,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;color:#0B1426;\'><table '
            "role='presentation' width='100%' cellspacing='0' cellpadding='0' "
            "style='padding:28px 16px;'><tr><td align='center'><table role='presentation' "
            "width='100%' cellspacing='0' cellpadding='0' "
            "style='max-width:580px;background:#FFFFFF;border:1px solid "
            "#E5DEC9;border-radius:16px;overflow:hidden;'><tr><td "
            "style='background:#0B1426;padding:22px 28px;border-bottom:2px solid "
            "#C9A24B;'><span style='font-family:Georgia,\"Times New "
            "Roman\",serif;font-size:22px;font-weight:700;color:#FAF8F4;'>"
            f"{html.escape(hotel_name)}"
            "</span></td></tr><tr><td style='padding:28px 28px 14px;'><h1 style='margin:0 "
            '0 8px;font-family:Georgia,"Times New Roman",serif;font-size:24px;color:#0B1426;\'>'
            f"{html.escape(heading)}"
            "</h1><p style='margin:0;font-size:14px;line-height:1.6;color:#334155;'>"
            f"{html.escape(intro)}"
            "</p></td></tr><tr><td style='padding:8px 28px 20px;'><table "
            "role='presentation' width='100%' cellspacing='0' cellpadding='0' "
            "style='background:#FAF8F4;border:1px solid "
            "#EAE3D2;border-radius:12px;padding:16px 20px;font-size:13px;'><tr><td "
            "style='padding:5px 0;color:#64748B;width:140px;'>Reservation code</td><td "
            "style='padding:5px 0;font-weight:700;color:#0B1426;'>"
            f"{html.escape(code)}"
            "</td></tr><tr><td style='padding:5px 0;color:#64748B;'>Restaurant</td><td "
            "style='padding:5px 0;font-weight:600;color:#0B1426;'>"
            f"{html.escape(restaurant_name)}"
            "</td></tr><tr><td style='padding:5px 0;color:#64748B;'>Date & time</td><td "
            "style='padding:5px 0;color:#0B1426;'>"
            f"{html.escape(date_str)}"
            " at "
            f"{html.escape(time_str)}"
            "</td></tr><tr><td style='padding:5px 0;color:#64748B;'>Party size</td><td "
            "style='padding:5px 0;color:#0B1426;'>"
            f"{party_size}"
            " guests</td></tr></table></td></tr>"
        )
        + (
            f"<tr><td align='center' style='padding:0 28px 24px;'>{btn_html}</td></tr>"
            if btn_html
            else ""
        )
        + (
            "<tr><td style='padding:16px 28px;background:#FAF8F4;border-top:1px solid "
            "#EAE3D2;font-size:12px;color:#64748B;'><div>"
            f"{html.escape(hotel_name)}"
            " · "
            f"{html.escape(hotel_address)}"
            " · "
            f"{html.escape(hotel_phone)}"
            "</div></td></tr></table></td></tr></table></body></html>"
        )
    )
    text_body = (
        f"{hotel_name} — {heading}\n\n"
        f"{intro}\n\n"
        f"Code: {code}\n"
        f"Restaurant: {restaurant_name}\n"
        f"Date & time: {date_str} at {time_str}\n"
        f"Party size: {party_size}\n"
        + (f"\nManage reservation: {manage_url}\n" if manage_url else "")
        + f"\n{hotel_name} · {hotel_address} · {hotel_phone}\n"
    )

    now = datetime.now(UTC)
    smtp_ready = is_smtp_configured()
    event_doc = {
        "booking_id": str(table_booking.get("_id") or ""),
        "booking_code": code,
        "type": email_type,
        "status": "queued" if smtp_ready else "failed",
        "error": None if smtp_ready else "email not sent (SMTP not configured)",
        "recipient_masked": mask_email(to_email),
        "subject": subject,
        "attempts": 0,
        "created_at": now,
        "updated_at": now,
    }
    res = await tdb["email_events"].insert_one(event_doc)
    if not smtp_ready:
        return "not_configured"

    asyncio.create_task(
        _deliver_booking_email_with_retries(
            hotel_id=tdb.hotel_id,
            event_id=res.inserted_id,
            to_email=to_email,
            from_name=hotel_name,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            ics_bytes=None,
        )
    )
    return "queued"


_FEEDBACK_EMAIL_COPY: dict[str, dict[str, dict[str, str]]] = {
    "en": {
        "feedback_invite": {
            "subject": "{hotel} — How was your stay?",
            "heading": "Thank you for staying with us",
            ("intro"): (
                "Dear {name}, we hope you had a wonderful stay at {hotel}. Please take a "
                "minute to share your feedback."
            ),
            "btn": "Share your feedback",
        },
        "feedback_reminder": {
            "subject": "{hotel} — Reminder: share your stay feedback",
            "heading": "We value your thoughts",
            ("intro"): (
                "Dear {name}, we would still love to hear about your recent stay at "
                "{hotel}. Your feedback helps us improve."
            ),
            "btn": "Rate your stay",
        },
    },
    "ar": {
        "feedback_invite": {
            "subject": "{hotel} — كيف كانت إقامتك؟",
            "heading": "شكراً لإقامتك معنا",
            ("intro"): (
                "عزيزي {name}، نأمل أن تكون قد استمتعت بإقامتك في {hotel}. يسعدنا تخصيص "
                "دقيقة لمشاركة رأيك."
            ),
            "btn": "شاركنا رأيك",
        },
        "feedback_reminder": {
            "subject": "{hotel} — تذكير: شاركنا تقييم إقامتك",
            "heading": "رأيك يهمنا",
            "intro": "عزيزي {name}، ما زلنا نتطلع لمعرفة رأيك حول إقامتك الأخيرة في {hotel}.",
            "btn": "قيّم إقامتك",
        },
    },
    "hi": {
        "feedback_invite": {
            "subject": "{hotel} — आपका प्रवास कैसा रहा?",
            "heading": "हमारे साथ रुकने के लिए धन्यवाद",
            ("intro"): (
                "प्रिय {name}, आशा है {hotel} में आपका प्रवास शानदार रहा। कृपया एक मिनट "
                "निकालकर अपना अनुभव साझा करें।"
            ),
            "btn": "फीडबैक दें",
        },
        "feedback_reminder": {
            "subject": "{hotel} — अनुस्मारक: अपने प्रवास का अनुभव साझा करें",
            "heading": "आपकी राय हमारे लिए महत्वपूर्ण है",
            "intro": "प्रिय {name}, हम अभी भी {hotel} में आपके हालिया प्रवास के बारे में सुनना पसंद करेंगे।",
            "btn": "प्रवास को रेट करें",
        },
    },
    "ru": {
        "feedback_invite": {
            "subject": "{hotel} — Как прошло ваше пребывание?",
            "heading": "Спасибо, что выбрали нас",
            ("intro"): (
                "Уважаемый(ая) {name}, надеемся, вам понравилось в {hotel}. Поделитесь, "
                "пожалуйста, впечатлением о проживании."
            ),
            "btn": "Оставить отзыв",
        },
        "feedback_reminder": {
            "subject": "{hotel} — Напоминание: оцените ваше пребывание",
            "heading": "Нам важно ваше мнение",
            ("intro"): (
                "Уважаемый(ая) {name}, мы будем рады узнать ваше мнение о недавнем "
                "пребывании в {hotel}."
            ),
            "btn": "Оценить пребывание",
        },
    },
}


async def queue_feedback_email(
    tdb: Any,
    *,
    feedback_doc: dict[str, Any],
    hotel_doc: dict[str, Any],
    email_type: str,
    feedback_url: str,
) -> str:
    """Queue a localized post-checkout feedback invite or reminder email."""
    to_email = str(feedback_doc.get("guest_email") or "").strip()
    if not to_email:
        return "skipped"
    lang = str(feedback_doc.get("guest_language") or "en")
    if lang not in _FEEDBACK_EMAIL_COPY:
        lang = "en"
    tpl = _FEEDBACK_EMAIL_COPY[lang][email_type]
    hotel_name = str(hotel_doc.get("name") or "Hotel")
    guest_name = str(feedback_doc.get("guest_name") or "Guest")
    subject = tpl["subject"].format(hotel=hotel_name)
    heading = tpl["heading"]
    intro = tpl["intro"].format(name=guest_name, hotel=hotel_name)

    html_body = (
        "<!doctype html><html><body "
        "style='margin:0;padding:0;background:#F6F3EC;font-family:-apple-syste"
        'm,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;color:#0B1426;\'><table '
        "role='presentation' width='100%' cellspacing='0' cellpadding='0' "
        "style='padding:28px 16px;'><tr><td align='center'><table role='presentation' "
        "width='100%' cellspacing='0' cellpadding='0' "
        "style='max-width:580px;background:#FFFFFF;border:1px solid "
        "#E5DEC9;border-radius:16px;overflow:hidden;'><tr><td "
        "style='background:#0B1426;padding:22px 28px;border-bottom:2px solid "
        "#C9A24B;'><span style='font-family:Georgia,\"Times New "
        "Roman\",serif;font-size:22px;font-weight:700;color:#FAF8F4;'>"
        f"{html.escape(hotel_name)}"
        "</span></td></tr><tr><td style='padding:28px 28px 16px;'><h1 style='margin:0 "
        '0 8px;font-family:Georgia,"Times New Roman",serif;font-size:24px;color:#0B1426;\'>'
        f"{html.escape(heading)}"
        "</h1><p style='margin:0;font-size:14px;line-height:1.6;color:#334155;'>"
        f"{html.escape(intro)}"
        "</p></td></tr><tr><td align='center' style='padding:8px 28px 28px;'><a href='"
        f"{html.escape(feedback_url, quote=True)}"
        "' style='display:inline-block;background:#C9A24B;color:#0B1426;font-s"
        "ize:14px;font-weight:700;text-decoration:none;padding:12px "
        "24px;border-radius:10px;'>"
        f"{tpl['btn']}"
        "</a></td></tr></table></td></tr></table></body></html>"
    )
    text_body = f"{hotel_name} — {heading}\n\n{intro}\n\n{feedback_url}\n"

    now = datetime.now(UTC)
    smtp_ready = is_smtp_configured()
    event_doc = {
        "booking_id": str(feedback_doc.get("_id") or ""),
        "booking_code": str(feedback_doc.get("booking_code") or ""),
        "type": email_type,
        "status": "queued" if smtp_ready else "failed",
        "error": None if smtp_ready else "email not sent (SMTP not configured)",
        "recipient_masked": mask_email(to_email),
        "subject": subject,
        "attempts": 0,
        "created_at": now,
        "updated_at": now,
    }
    res = await tdb["email_events"].insert_one(event_doc)
    if not smtp_ready:
        return "not_configured"

    asyncio.create_task(
        _deliver_booking_email_with_retries(
            hotel_id=tdb.hotel_id,
            event_id=res.inserted_id,
            to_email=to_email,
            from_name=hotel_name,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            ics_bytes=None,
        )
    )
    return "queued"


async def queue_simple_stay_email(
    tdb: TenantDatabase,
    *,
    hotel_doc: dict[str, Any],
    to_email: str,
    guest_name: str,
    language: str,
    email_type: str,
    subject: str,
    heading: str,
    body_lines: list[str],
    cta_label: str | None = None,
    cta_url: str | None = None,
    booking_code: str = "",
) -> str:
    """Queue a background stay modification email and record it in email_events."""
    clean_email = to_email.strip()
    if not clean_email:
        return "skipped"
    hotel_name = str(hotel_doc.get("name") or "Hotel")
    lines_html = "".join(
        (
            "<p style='margin:0 0 8px;font-size:14px;line-height:1.6;color:#334155;'>"
            f"{html.escape(line)}"
            "</p>"
        )
        for line in body_lines
    )
    cta_html = (
        (
            "<tr><td align='center' style='padding:8px 28px 28px;'><a href='"
            f"{html.escape(cta_url, quote=True)}"
            "' style='display:inline-block;background:#C9A24B;color:#0B1426;font-s"
            "ize:14px;font-weight:700;text-decoration:none;padding:12px "
            "24px;border-radius:10px;'>"
            f"{html.escape(cta_label or 'Continue')}"
            "</a></td></tr>"
        )
        if cta_url
        else ""
    )
    html_body = (
        "<!doctype html><html><body "
        "style='margin:0;padding:0;background:#F6F3EC;font-family:-apple-syste"
        'm,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;color:#0B1426;\'><table '
        "role='presentation' width='100%' cellspacing='0' cellpadding='0' "
        "style='padding:28px 16px;'><tr><td align='center'><table role='presentation' "
        "width='100%' cellspacing='0' cellpadding='0' "
        "style='max-width:580px;background:#FFFFFF;border:1px solid "
        "#E5DEC9;border-radius:16px;overflow:hidden;'><tr><td "
        "style='background:#0B1426;padding:22px 28px;border-bottom:2px solid "
        "#C9A24B;'><span style='font-family:Georgia,\"Times New "
        "Roman\",serif;font-size:22px;font-weight:700;color:#FAF8F4;'>"
        f"{html.escape(hotel_name)}"
        "</span></td></tr><tr><td style='padding:28px 28px 16px;'><h1 style='margin:0 "
        '0 12px;font-family:Georgia,"Times New '
        "Roman\",serif;font-size:22px;color:#0B1426;'>"
        f"{html.escape(heading)}"
        "</h1><p style='margin:0 0 10px;font-size:14px;color:#0B1426;'>Dear "
        f"{html.escape(guest_name)}"
        ",</p>"
        f"{lines_html}"
        "</td></tr>"
        f"{cta_html}"
        "</table></td></tr></table></body></html>"
    )
    text_body = (
        f"{hotel_name} — {heading}\n\nDear {guest_name},\n\n"
        + "\n".join(body_lines)
        + (f"\n\n{cta_url}\n" if cta_url else "\n")
    )

    now = datetime.now(UTC)
    smtp_ready = is_smtp_configured()
    event_doc = {
        "booking_id": "",
        "booking_code": booking_code,
        "type": email_type,
        "language": language,
        "status": "queued" if smtp_ready else "failed",
        "error": None if smtp_ready else "email not sent (SMTP not configured)",
        "recipient_masked": mask_email(clean_email),
        "subject": subject,
        "attempts": 0,
        "created_at": now,
        "updated_at": now,
    }
    res = await tdb["email_events"].insert_one(event_doc)
    if not smtp_ready:
        return "not_configured"
    asyncio.create_task(
        _deliver_booking_email_with_retries(
            hotel_id=tdb.hotel_id,
            event_id=res.inserted_id,
            to_email=clean_email,
            from_name=hotel_name,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            ics_bytes=None,
        )
    )
    return "queued"
