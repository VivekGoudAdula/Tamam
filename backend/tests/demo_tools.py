"""Run only through the dedicated local demo commands."""

import os
import socket
import ssl
from datetime import date
from pathlib import Path

import pytest
from demo_data import STAFF, login, seed_river
from dotenv import dotenv_values


def reachable(host, port, tls=False):
    try:
        with socket.create_connection((host, int(port)), timeout=6) as sock:
            if tls:
                with ssl.create_default_context().wrap_socket(sock, server_hostname=host):
                    return True
            return sock.recv(3) == b"220"
    except (OSError, ValueError, TypeError):
        return False


@pytest.mark.asyncio
async def test_demo(lab, pytestconfig):
    mode = pytestconfig.getoption("--river-state")
    assert mode in ("reset", "check")
    if mode == "reset":
        await seed_river(lab)
        for name in ("mira", "robin"):
            await login(lab, name)
        print("River House reset. Demo staff and manager login verified.")
        return
    failures = []

    def check(label, ok):
        if not ok:
            failures.append(label)
        print(("\033[32m[PASS]" if ok else "\033[31m[FAIL]") + "\033[0m " + label)

    env = dotenv_values(Path(__file__).resolve().parents[1] / ".env", interpolate=False)
    if "APP_BASE_URL" in os.environ:
        env["APP_BASE_URL"]=os.environ["APP_BASE_URL"]
    for name in (
        "GROQ_API_KEY",
        "JWT_SECRET",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USER",
        "SMTP_PASSWORD",
        "MAIL_FROM",
        "CASHFREE_APP_ID",
        "CASHFREE_SECRET_KEY",
        "APP_BASE_URL",
    ):
        check(name, bool((env.get(name) or "").strip()))
    check("CASHFREE_ENV sandbox", env.get("CASHFREE_ENV") == "sandbox")
    health = (await lab.api.get("/health")).json()
    check("FastAPI /health", health.get("status") == "ok")
    check("Local MongoDB", health.get("db") == "connected")
    check("River House active", lab.hotel.get("status") == "active")
    db = lab.db
    for flag in ("booking", "tables", "feedback", "leads_concierge"):
        check(flag, lab.hotel.get("modules", {}).get(flag))
    check("Published", await db["settings"].find_one({"key": "public_page", "published": True}))
    check(
        "Manager",
        await db["users"].find_one(
            {"role": "manager", "active": True, "password_hash": {"$ne": None}}
        ),
    )
    payload = await db["settings"].find_one({"key": "demo_booking"})
    start = (payload or {}).get("payload", {}).get("check_in", "")
    check("Upcoming booking fixture", start > str(date.today()))
    for dept, (name, languages) in STAFF.items():
        email = name.lower() + "@example.com"
        staff = await db["staff"].find_one({"email": email, "department": dept, "active": True})
        account = await db["users"].find_one({"email": email, "role": "staff", "active": True})
        shift = await db["shifts"].find_one(
            {"staff_email": email, "date": start, "shift": "morning"}
        )
        check(
            f"{dept} {name} {'/'.join(languages)} morning",
            staff
            and account
            and str(account["_id"]) == staff.get("user_id")
            and account.get("password_hash")
            and set(languages) <= set(staff.get("languages", []))
            and shift,
        )
    check("Garden 401 clean", await db["rooms"].find_one({"number": "401", "status": "clean"}))
    types = await db["room_types"].find({}).to_list(None)
    check("Room types", types)
    for room in types:
        photos = room.get("photos", [])
        check(
            "Room rate and readable photo",
            room.get("nightly_rate", 0) > 0
            and photos
            and await db.gridfs_bucket("room_photos").download_bytes(photos[0]),
        )
    outlets = await db["restaurants"].find({}).to_list(None)
    check("Restaurants", outlets)
    for outlet in outlets:
        check(
            "Open dining slot",
            await db["slots"].find_one(
                {
                    "restaurant_id": str(outlet["_id"]),
                    "date": start,
                    "blocked": False,
                    "$expr": {"$gt": ["$seats_total", "$seats_booked"]},
                }
            ),
        )
    check("Hotel info", await db["hotel_info"].find_one({"text": {"$type": "string", "$ne": ""}}))
    host = env.get("SMTP_HOST")
    port = env.get("SMTP_PORT")
    check("SMTP greeting or TLS only", host and reachable(host, port, port == "465"))
    check("Cashfree sandbox TLS only", reachable("sandbox.cashfree.com", 443, True))
    if failures:
        pytest.fail(f"{len(failures)} readiness checks failed", pytrace=False)
