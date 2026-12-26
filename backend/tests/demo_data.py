"""Single source for the reset command and browser walkthrough."""

from datetime import date, timedelta
from pathlib import Path

from test_journey import ok, prepare

from app.security import hash_password

STAFF = {
    "housekeeping": ("Mira", ["hi", "en"]),
    "engineering": ("Leo", ["en", "hi"]),
    "front_desk": ("Aya", ["ar", "en"]),
    "security": ("Sam", ["en", "ar"]),
    "fnb": ("Ravi", ["hi", "en"]),
}


async def seed_river(lab):
    lab.booking = await prepare(lab)
    start = date.fromisoformat(lab.booking["check_in"])
    db = lab.db
    password = hash_password(lab.cfg.seed_password)
    for dept, (name, languages) in {**STAFF, "management": ("Robin", ["en"])}.items():
        email = name.lower() + "@example.com"
        role = "manager" if dept == "management" else "staff"
        uid = (
            await db["users"].insert_one(
                dict(
                    name=name,
                    email=email,
                    role=role,
                    password_hash=password,
                    department=dept if role == "staff" else None,
                    active=True,
                )
            )
        ).inserted_id
        if role == "staff":
            await db["staff"].insert_one(
                dict(
                    name=name,
                    email=email,
                    user_id=str(uid),
                    department=dept,
                    languages=languages,
                    active=True,
                    shift_toggle="ended" if name == "Mira" else "started",
                )
            )
            await db["shifts"].insert_one(
                dict(
                    staff_name=name,
                    staff_email=email,
                    department=dept,
                    date=str(start),
                    shift="morning",
                )
            )
    photo = Path(__file__).resolve().parents[2] / "frontend/public/bg.png"
    photo_id = await db.gridfs_bucket("room_photos").upload_bytes(
        "river-preview.png", photo.read_bytes(), content_type="image/png"
    )
    await db["room_types"].update_one({"name": "Garden"}, {"$set": {"photos": [photo_id]}})
    rid = (
        await db["restaurants"].insert_one(
            dict(
                name="Orchid",
                slug="orchid",
                cuisine="Indian",
                auto_confirm=True,
                max_party_size=6,
            )
        )
    ).inserted_id
    for offset in (0, 1):
        await db["slots"].insert_one(
            dict(
                restaurant_id=str(rid),
                restaurant_name="Orchid",
                restaurant_slug="orchid",
                date=str(start + timedelta(days=offset)),
                time="19:00",
                seats_total=12,
                seats_booked=0,
                blocked=False,
            )
        )
    await db["hotel_info"].insert_one(dict(title="Breakfast", text="Orchid, 07:00 to 10:00."))
    await db["settings"].insert_one(dict(key="demo_booking", payload=lab.booking))


async def login(lab, name):
    result = ok(
        await lab.api.post(
            "/auth/login", json={"email": name + "@example.com", "password": lab.cfg.seed_password}
        )
    )
    headers = {"Authorization": "Bearer " + result["access_token"]}
    assert ok(await lab.api.get("/auth/me", headers=headers))["role"] == result["role"]
    return headers
