from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId
from test_journey import arrive, ok, user

from app.tenant import tenant_db

pytestmark = pytest.mark.asyncio


async def test_role_families(lab):
    guest = await arrive(lab)
    sessions = {
        "guest": guest,
        "staff": await user(lab.db, "staff", "Mira", "housekeeping"),
        "manager": await user(lab.db, "manager", "Robin"),
        "super_admin": await user(lab.db, "super_admin", "Sam"),
    }
    matrix = {
        "/guest/home": {"guest"},
        "/guest/chat": {"guest"},
        "/staff/availability": {"staff"},
        "/staff/tasks": {"staff", "manager"},
        "/tasks": {"staff", "manager"},
        "/manager/overview": {"manager"},
        "/manager/public-page": {"manager"},
        "/manager/hotel-setup/profile": {"manager"},
        "/manager/audit": {"manager"},
        "/manager/bookings": {"manager"},
        "/manager/payments": {"manager"},
        "/platform/overview": {"super_admin"},
        "/auth/me": set(sessions),
    }
    for route, allowed in matrix.items():
        assert (await lab.api.get(route)).status_code == 401, route
        for role, auth in sessions.items():
            response = await lab.api.get(route, headers=auth)
            assert response.status_code == (200 if role in allowed else 403), (role, route)
            for value in (lab.cfg.jwt_secret, lab.cfg.seed_password, lab.cfg.cashfree_secret_key):
                assert value not in response.text
    for auth in sessions.values():
        ok(await lab.api.get("/public/hotels/river", headers=auth))


async def test_tenant_resources(lab):
    guest = await arrive(lab)
    manager = await user(lab.db, "manager", "Robin")
    staff = await user(lab.db, "staff", "Mira", "housekeeping")
    other = {
        **lab.hotel,
        "_id": ObjectId(),
        "name": "Harbour Lodge",
        "slug": "harbour",
        "timezone": "Europe/London",
        "currency": "GBP",
        "country": "UK",
        "city": "London",
    }
    await lab.raw.hotels.insert_one(other)
    db = tenant_db(lab.raw, str(other["_id"]))
    await db["settings"].insert_one({"key": "public_page", "published": True})
    result = ok(await lab.api.get("/public/hotels/harbour"))
    assert "Harbour Lodge" in str(result) and "River House" not in str(result)
    today = datetime.now(UTC).date()
    search = ok(
        await lab.api.get(
            "/public/hotels/harbour/availability",
            params={
                "check_in": str(today + timedelta(days=1)),
                "check_out": str(today + timedelta(days=2)),
            },
        )
    )
    assert search["currency"] == "GBP" and not search["room_types"]
    oid = ObjectId()
    for name in (
        "tasks",
        "rooms",
        "room_types",
        "restaurants",
        "slots",
        "hotel_info",
        "inventory",
        "approvals",
        "alerts",
        "translations",
        "staff",
        "eval_runs",
        "reservations",
        "voice_outbox",
        "public_photos",
        "public_leads",
        "bookings",
        "payments",
        "feedback_requests",
        "table_bookings",
        "staff_notifications",
        "callback_requests",
    ):
        await db[name].insert_one({"_id": oid, "number": "987"})
    await db["voice_calls"].insert_one({"call_id": str(oid)})
    checks = {
        "manager/voice/calls/#/callback": "POST",
        "tasks/#": "GET",
        "tasks/#/assign": "POST",
        "tasks/#/acknowledge": "POST",
        "tasks/#/complete": "POST",
        "tasks/#/cancel": "POST",
        "tasks/#/reopen": "POST",
        "tasks/rooms/987/status": "PATCH",
        "guest/requests/#/confirm": "POST",
        "guest/requests/#/report-issue": "POST",
        "guest/requests/#/cancel": "POST",
        "staff/notifications/#/read": "POST",
        "manager/approvals/#/approve": "POST",
        "manager/approvals/#/reject": "POST",
        "manager/alerts/#/acknowledge": "POST",
        "manager/translations/#/rate": "POST",
        "manager/eval/runs/#": "GET",
        "manager/eval/runs/#/progress": "GET",
        "manager/reservations/#/checkout": "POST",
        "manager/team/#": "PATCH",
        "manager/voice/outbox/#/mark-sent": "POST",
        "manager/public-page/photos/#": "GET DELETE",
        "manager/leads/#/reveal": "POST",
        "manager/leads/#": "PATCH",
        "manager/bookings/#": "GET",
        "manager/payments/#/refund": "POST",
        "manager/feedback/#": "GET",
        "manager/feedback/#/handle": "POST",
        "manager/feedback/#/reveal": "POST",
        "manager/table-bookings/#/confirm": "POST",
        "manager/table-bookings/#/move": "POST",
        "guest/callbacks/#": "GET",
        "guest/callbacks/#/cancel": "POST",
    }
    for suffix in (
        "cancel",
        "release",
        "resend-confirmation",
        "regenerate-links",
        "checkout",
        "settle-balance",
    ):
        checks["manager/bookings/#/" + suffix] = "POST"
    for suffix in ("deactivate", "reactivate", "resend-invite", "reset-password"):
        checks["manager/team/#/" + suffix] = "POST"
    for suffix, methods in {
        "room-types/#": "PUT DELETE",
        "rooms/#": "PUT DELETE",
        "restaurants/#": "PUT",
        "restaurants/#/slots": "GET",
        "slots/#": "PATCH",
        "inventory/#": "PUT",
        "inventory/#/restock": "POST",
        "inventory/#/adjust": "POST",
        "info/#": "PUT DELETE",
        "room-types/#/photos/#": "GET DELETE",
    }.items():
        checks["manager/hotel-setup/" + suffix] = methods
    issues = []
    for route, methods in checks.items():
        auth = (
            guest if route.startswith("guest") else staff if route.startswith("staff") else manager
        )
        payload = dict(
            reason="Test case",
            note="test",
            staff_id=str(oid),
            approved=True,
            internal_note="test",
            name="River",
            capacity=2,
            bed_type="Twin",
            nightly_rate=10,
            cuisine="Italian",
            blocked=True,
            delta=1,
            amount=1,
            title="River",
            text="Test",
            date=str(today),
            time="18:00",
        )
        if "leads" in route:
            payload["status"] = "closed"
        if "rooms/" in route:
            payload["status"] = "available"
        for method in methods.split():
            res = await lab.api.request(
                method,
                "/" + route.replace("#", str(oid)),
                headers=auth,
                json=payload if method in ("PUT", "POST", "PATCH") else None,
            )
            if res.status_code != 404:
                issues.append(
                    (method, route, res.status_code, res.text[:100] if not res.is_success else "")
                )
    upload = await lab.api.post(
        f"/manager/hotel-setup/room-types/{oid}/photos",
        headers=manager,
        files={"file": ("test.png", b"", "image/png")},
    )
    assert upload.status_code == 404
    print("Tenant route checks", sum(len(m.split()) for m in checks.values()) + 1)
    assert not issues
