import asyncio
import base64
import hashlib
import hmac
import json
import re
import time
from datetime import UTC, datetime, timedelta

import pytest
import time_machine

from app.booking_service import expire_stale_holds
from app.checkout_feedback_service import process_checkout_and_feedback_tick
from app.recovery import run_recovery_tick
from app.security import create_access_token

pytestmark = pytest.mark.asyncio
PUBLIC = "/public/hotels/river"
TOWELS = "Please bring 2 towels"


def ok(response):
    assert response.is_success, (response.status_code, response.text[:160])
    return response.json()


async def user(db, role, name, department=None):
    email = name.lower() + "@example.com"
    uid = (
        await db["users"].insert_one(
            dict(name=name, email=email, role=role, department=department, active=True)
        )
    ).inserted_id
    if role == "staff":
        await db["staff"].insert_one(
            dict(
                name=name,
                email=email,
                user_id=str(uid),
                department=department,
                shift_toggle="started",
                languages=["hi", "en"],
                active=True,
            )
        )
    token = create_access_token(str(uid), role, hotel_id=db.hotel_id)
    return {"Authorization": "Bearer " + token}


async def prepare(lab):
    if hasattr(lab, "booking"):
        return lab.booking
    db = lab.db
    await db["settings"].insert_one({"key": "public_page", "published": True})
    await db["room_types"].insert_one(dict(name="Garden", capacity=2, nightly_rate=1200))
    await db["rooms"].insert_one(dict(number="401", type="Garden", status="clean"))
    start = datetime.now(UTC).date() + timedelta(days=4)
    return dict(
        room_type="Garden",
        check_in=str(start),
        check_out=str(start + timedelta(days=2)),
        adults=2,
        name="Alex Vale",
        email="alex@example.com",
        phone="5550100000",
        special_requests="Quiet room",
        consent=True,
    )


async def reserve(lab, before_payment=None):
    payload = await prepare(lab)
    api = lab.api
    assert "River House" in str(ok(await api.get(PUBLIC)))
    dates = {k: payload[k] for k in ("check_in", "check_out")}
    found = ok(await api.get(PUBLIC + "/availability", params=dates))
    assert found["room_types"][0]["free_count"] == 1 and found["currency"] == "INR"
    hold = ok(await api.post(PUBLIC + "/holds", json=payload))
    assert datetime.fromisoformat(hold["hold_expires_at"]) > datetime.now(UTC)
    url = "/public/bookings/" + hold["booking_token"]
    if before_payment:
        await before_payment(hold["booking_token"])
    ok(await api.post(url + "/pay"))
    (link,) = lab.links.values()
    link.update(link_status="PAID", order_id="order-test")
    return link


async def webhook(lab, link, invalid=False):
    stamp = str(int(time.time() * 1000))
    body = json.dumps(
        {
            "type": "LINK_EVENT",
            "data": {
                "link_id": link["link_id"],
                "link_amount": link["amount"],
                "link_status": "PAID",
            },
        }
    ).encode()
    key = lab.cfg.cashfree_secret_key.encode()
    signature = base64.b64encode(hmac.digest(key, stamp.encode() + body, hashlib.sha256)).decode()
    return await lab.api.post(
        "/webhooks/cashfree",
        content=body,
        headers={
            "x-webhook-timestamp": stamp,
            "x-webhook-id": "evt1",
            "x-webhook-signature": "wrong" if invalid else signature,
        },
    )


async def wait_mail(lab, fragment):
    for _ in range(100):
        for mail in lab.mail:
            if fragment in mail[2]:
                return mail[2]
        await asyncio.sleep(0.02)
    pytest.fail("Missing mail in sink")


async def paid(lab, before_payment=None):
    link = await reserve(lab, before_payment)
    assert (await webhook(lab, link, True)).status_code == 401
    assert not await lab.db["reservations"].count_documents({})
    for result in await asyncio.gather(*(webhook(lab, link) for _ in range(2))):
        ok(result)
    assert ok(await webhook(lab, link))["status"] == "duplicate"
    assert await lab.db["reservations"].count_documents({}) == 1
    booking = await lab.db["bookings"].find_one({"status": "confirmed"})
    assert booking["payment_status"] == "paid"
    mail = await wait_mail(lab, "/s/")
    for text in ("River House", "INR", booking["policy_snapshot"]["policy_text"]):
        assert text in mail
    manage = re.search(r"/b/([\w-]+)", mail)[1]
    stay = re.search(r"/s/([\w.-]+)", mail)[1]
    result = ok(await lab.api.get("/public/manage/" + manage))
    assert result["stay_url"].endswith(stay)
    return manage, stay


async def test_wrong_amount(lab):
    link = await reserve(lab)
    link["amount"] -= 0.01
    ok(await webhook(lab, link))
    assert await lab.db["payments"].find_one({"status": "failed"})
    assert not await lab.db["reservations"].count_documents({})
    assert await lab.db["audit_events"].find_one({"action": "payment.failed"})


async def test_same_room_prearrival(lab, scripted):
    _, token = await paid(lab)
    db, api = lab.db, lab.api
    own = await db["reservations"].find_one({})
    other = {
        **own,
        "guest_name": "Taylor Lane",
        "guest_email": "lane@example.com",
        "booking_code": "OTHER",
        "status": "in_house",
        "stay_nonce": "fixture",
        "check_in": own["check_in"] - timedelta(days=5),
        "check_out": own["check_in"] - timedelta(days=1),
    }
    del other["_id"]
    oid = (await db["reservations"].insert_one(other)).inserted_id
    from app.security import create_stay_qr_token

    async def session(link):
        login = ok(await api.post("/auth/stay-login", json={"token": link}))
        return {"Authorization": "Bearer " + login["access_token"]}

    prior = await session(create_stay_qr_token(str(oid), "fixture"))
    guest = await session(token)
    ok(await api.post("/guest/chat", headers=prior, json={"message": "Fix AC"}))
    ok(await api.post("/guest/chat", headers=guest, json={"message": TOWELS}))
    for auth, expected, hidden in ((guest, TOWELS, "Fix AC"), (prior, "Fix AC", TOWELS)):
        history = str(ok(await api.get("/guest/chat", headers=auth)))
        assert expected in history and hidden not in history
        assert len(ok(await api.get("/guest/requests", headers=auth))) == 1
    prompt = scripted.calls[-1]["messages"][0]["content"]
    assert own["booking_code"] in prompt and "OTHER" not in prompt
    # Test the morning of departure and the two-hour local grace boundary.
    lab.clock.move_to(own["check_out"].replace(tzinfo=UTC, hour=8, minute=29))
    await session(token)
    lab.clock.shift(timedelta(minutes=2))
    assert (await api.post("/auth/stay-login", json={"token": token})).status_code == 401


async def test_late_cancellation(lab):
    manage, _ = await paid(lab)
    lab.clock.shift(timedelta(days=3))
    ok(await lab.api.post("/public/manage/" + manage + "/cancel", json={"reason": "Changed plans"}))
    assert not lab.refunds
    assert await lab.db["bookings"].find_one({"status": "cancelled"})


async def test_cancel(lab):
    manage, _ = await paid(lab)
    ok(await lab.api.post("/public/manage/" + manage + "/cancel", json={"reason": "Changed plans"}))
    assert await lab.db["bookings"].find_one({"status": "cancelled"})
    assert lab.refunds[0]["amount"] == next(iter(lab.links.values()))["amount"]


async def test_last_room(lab):
    data = await prepare(lab)
    dates = dict(check_in=data["check_out"], check_out=data["check_in"])
    assert (await lab.api.get(PUBLIC + "/availability", params=dates)).status_code == 422
    replies = await asyncio.gather(
        *(
            lab.api.post(PUBLIC + "/holds", json={**data, "email": f"alex{i}@example.com"})
            for i in range(3)
        )
    )
    assert sorted(r.status_code for r in replies) == [201, 409, 409]
    assert await lab.db["audit_events"].count_documents({"action": "booking.held"}) == 1
    with time_machine.travel(datetime.now(UTC) + timedelta(hours=1)):
        assert await expire_stale_holds(lab.db) == 1
        ok(await lab.api.post(PUBLIC + "/holds", json=data))


async def arrive(lab):
    manage, stay = await paid(lab)
    api = lab.api
    login = ok(await api.post("/auth/stay-login", json={"token": stay}))
    guest = {"Authorization": "Bearer " + login["access_token"]}
    info = ok(await api.get("/guest/stay-info", headers=guest))
    assert info["stay_status"] == "upcoming" and info["manage_token"] == manage
    assert info["pre_arrival"]["special_requests"] == "Quiet room"
    ok(await api.patch("/guest/pre-arrival", headers=guest, json={"arrival_time": "16:00"}))
    lab.clock.shift(timedelta(days=4))
    # Simulate the external arrival event. No manager check-in endpoint exists.
    changed = await lab.db["reservations"].update_one(
        {"booking_code": info["booking_code"], "arrival_time": "16:00"},
        {"$set": {"status": "in_house"}},
    )
    assert changed.modified_count
    login = ok(await api.post("/auth/stay-login", json={"token": stay}))
    guest = {"Authorization": "Bearer " + login["access_token"]}
    assert ok(await api.get("/guest/stay-info", headers=guest))["stay_status"] == "in_house"
    return guest


async def test_primary(lab, scripted, iteration):
    guest = await arrive(lab)
    api, db = lab.api, lab.db
    staff = await user(db, "staff", "Mira", "housekeeping")
    manager = await user(db, "manager", "Robin")
    payload = dict(message=TOWELS, client_message_id="request-1")
    for _ in range(2):
        response = ok(await api.post("/guest/chat", headers=guest, json=payload))
        assert len(response["tasks_created"]) == 1
    assert await db["tasks"].count_documents({}) == 1
    await run_recovery_tick(db)
    task = await db["tasks"].find_one({})
    assert task["assigned_to_name"] == "Mira"
    assert "2" in task["instruction"]["local"] and task["instruction"]["language"] == "hi"
    tid = str(task["_id"])
    for action in ("acknowledge", "complete"):
        ok(await api.post(f"/tasks/{tid}/{action}", headers=staff, json={"note": "2 तौलिए दिए"}))
    assert (await db["tasks"].find_one({}))["note_en"] == "Delivered 2 towels"
    ok(await api.post(f"/guest/requests/{tid}/confirm", headers=guest, json={}))
    trace = ok(
        await api.get("/manager/audit", params={"task_id": tid, "order": "asc"}, headers=manager)
    )
    assert [e["action"] for e in trace["items"]] == [
        "task.created",
        "task.assigned",
        "task.acknowledged",
        "task.completed",
        "room.status_changed",
        "task.confirmation_requested",
        "task.confirmed",
    ]
    for tab in (
        "analytics",
        "audit",
        "agent-runs",
        "translations",
        "alerts",
        "approvals",
        "security",
    ):
        ok(await api.get("/manager/" + tab, headers=manager))
    ok(await api.post("/guest/chat", headers=guest, json={"message": "Fix AC"}))
    await run_recovery_tick(db)
    card = ok(await api.post("/guest/chat", headers=guest, json={"message": "Check out now"}))
    assert card["checkout_cards"]
    checkout = ok(await api.post("/guest/checkout", headers=guest))
    assert await db["tasks"].find_one({"title": "Fix AC", "status": "cancelled"})
    assert await db["tasks"].find_one({"title": {"$regex": "^Turnover"}})
    with time_machine.travel(datetime.now(UTC) + timedelta(hours=4)):
        await process_checkout_and_feedback_tick(db, lab.hotel)
        token = checkout["feedback_token"]
        await wait_mail(lab, "/f/" + token)
        url = "/public/feedback/" + token
        ok(await api.get(url))
        ok(await api.post(url, json={"overall_rating": 2}))
        assert not await db["tasks"].count_documents({"source": "feedback"})
        ok(
            await api.post(
                url,
                json={
                    "overall_rating": 2,
                    "contact_requested": True,
                    "comment": "Noise. alex@example.com",
                },
            )
        )
    assert "alex@example.com" not in (await db["feedback_requests"].find_one({}))["comment"]
    assert await db["tasks"].find_one({"source": "feedback"})
    actions = await db["audit_events"].distinct("action")
    assert {
        "booking.held",
        "booking.confirmed",
        "payment.paid",
        "task.assigned",
        "task.acknowledged",
        "task.completed",
        "checkout.completed",
        "feedback.recovery_created",
        "feedback.submitted",
    } <= set(actions)


async def test_prearrival_reminder(lab):
    from app.recovery import _process_pre_arrival_reminders

    _, stay = await paid(lab)
    lab.mail.clear()
    booking = await lab.db["bookings"].find_one({})
    check_in = booking["check_in"].replace(tzinfo=UTC)
    lab.clock.move_to(check_in - timedelta(hours=25))
    await _process_pre_arrival_reminders(lab.db)
    assert not await lab.db["bookings"].find_one({"pre_arrival_sent_at": {"$exists": True}})
    lab.clock.shift(timedelta(hours=2))
    await asyncio.gather(*(_process_pre_arrival_reminders(lab.db) for _ in range(2)))
    await _process_pre_arrival_reminders(lab.db)
    assert "River House" in await wait_mail(lab, "/s/" + stay)
    assert len(lab.mail) == 1
