"""Deterministic synthetic hotel data generator and reset logic for Al Noor Grand Dubai."""

import random
import secrets
from datetime import UTC, datetime, time, timedelta
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

HOTEL_NAME = "Al Noor Grand Dubai"
SANDBOX_SEED = 20261204

SANDBOX_COLLECTIONS = (
    "rooms",
    "guests",
    "reservations",
    "staff",
    "shifts",
    "restaurants",
    "slots",
    "inventory",
)

FIRST_NAMES = [
    "Ahmed", "Fatima", "Mohammed", "Aisha", "Omar", "Mariam", "Khalid", "Noura",
    "Priya", "Rohan", "Ananya", "Vikram", "Elena", "Dmitry", "Sofia", "Ivan",
    "James", "Claire", "Oliver", "Hannah", "Tariq", "Zainab", "Hassan", "Leila",
    "Saeed", "Hessa", "Youssef", "Salma", "Arjun", "Meera",
]

LAST_NAMES = [
    "Al Maktoum", "Al Nahyan", "Al Suwaidi", "Al Mazrouei", "Sharma", "Patel",
    "Nair", "Kapoor", "Ivanov", "Petrova", "Smirnov", "Volkov", "Smith",
    "Taylor", "Brown", "Wilson", "Haddad", "Khoury", "Mansour", "Farah",
]

NATIONALITIES = [
    ("AE", "ar"), ("SA", "ar"), ("EG", "ar"), ("LB", "ar"),
    ("GB", "en"), ("US", "en"), ("AU", "en"), ("SG", "en"),
    ("IN", "hi"), ("RU", "ru"),
]

STAFF_LANGUAGES = ["ar", "en", "hi", "ur", "tl", "ml"]


def _generate_rooms(rng: random.Random) -> list[dict[str, Any]]:
    """Generate 200 rooms across 10 floors x 20 rooms with connecting family pairs."""
    rooms: list[dict[str, Any]] = []
    for floor in range(1, 11):
        for pos in range(1, 21):
            number = f"{floor}{pos:02d}"
            if floor >= 9 and pos >= 17:
                room_type = "suite"
            elif pos in (5, 6, 7, 8) and floor in (3, 4, 5):
                room_type = "family"
            elif pos >= 13:
                room_type = "deluxe"
            else:
                room_type = "standard"

            connecting_to = None
            if room_type == "family":
                pair_pos = pos + 1 if pos % 2 == 1 else pos - 1
                connecting_to = f"{floor}{pair_pos:02d}"

            rooms.append(
                {
                    "number": number,
                    "floor": floor,
                    "type": room_type,
                    "status": "clean",
                    "connecting_to": connecting_to,
                }
            )

    # Plant 4 out_of_order rooms and 12 dirty rooms deterministically.
    indices = list(range(len(rooms)))
    rng.shuffle(indices)
    for idx in indices[:4]:
        rooms[idx]["status"] = "out_of_order"
    for idx in indices[4:16]:
        rooms[idx]["status"] = "dirty"
    for idx in indices[16:60]:
        rooms[idx]["status"] = "inspected"

    return rooms


def _generate_guests(rng: random.Random, count: int = 150) -> list[dict[str, Any]]:
    """Generate synthetic guests with example.com emails and language preferences."""
    guests: list[dict[str, Any]] = []
    tiers = ["none"] * 6 + ["member"] * 3 + ["vip"]

    for idx in range(1, count + 1):
        first = rng.choice(FIRST_NAMES)
        last = rng.choice(LAST_NAMES)
        nationality, pref_lang = rng.choice(NATIONALITIES)
        guests.append(
            {
                "name": f"{first} {last}",
                "email": f"guest{idx:03d}@example.com",
                "phone": f"+97150000{idx:04d}",
                "nationality": nationality,
                "preferred_language": pref_lang,
                "reply_language": pref_lang,
                "tier": rng.choice(tiers),
            }
        )
    return guests


def _generate_reservations(
    rng: random.Random,
    now: datetime,
    rooms: list[dict[str, Any]],
    guests: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Generate ~85% occupancy reservations with zero overlapping dates per room."""
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    available_rooms = [r for r in rooms if r["status"] != "out_of_order"]
    rng.shuffle(available_rooms)

    # 167 / 196 ~= 85% occupancy tonight (in_house + arriving)
    in_house_count = 135
    arriving_count = 32
    departing_count = 18
    upcoming_count = 20

    reservations: list[dict[str, Any]] = []
    booked_ranges: dict[str, list[tuple[datetime, datetime]]] = {}
    guest_idx = 0

    def next_guest() -> dict[str, Any]:
        nonlocal guest_idx
        g = guests[guest_idx % len(guests)]
        guest_idx += 1
        return g

    def can_book(room_num: str, start: datetime, end: datetime) -> bool:
        for existing_start, existing_end in booked_ranges.get(room_num, []):
            if start < existing_end and end > existing_start:
                return False
        return True

    def add_booking(room_num: str, start: datetime, end: datetime, status: str) -> None:
        guest = next_guest()
        booked_ranges.setdefault(room_num, []).append((start, end))
        code = f"TM-{1001 + len(reservations)}"
        reservations.append(
            {
                "booking_code": code,
                "stay_nonce": secrets.token_hex(6),
                "guest_name": guest["name"],
                "guest_email": guest["email"],
                "room_number": room_num,
                "check_in": start,
                "check_out": end,
                "status": status,
            }
        )

    # 1. In-house guests (checked in 1-4 days ago, checking out in 1-4 days)
    for idx, room in enumerate(available_rooms[:in_house_count]):
        ci = today - timedelta(days=rng.randint(1, 4))
        co = today + timedelta(days=rng.randint(1, 4))
        if idx == 0:
            # Ensure the seeded demo reservation is always active in-house.
            booked_ranges.setdefault(room["number"], []).append((ci, co))
            reservations.append(
                {
                    "booking_code": "TM-1001",
                    "stay_nonce": secrets.token_hex(6),
                    "guest_name": "Layla Al Mansoori",
                    "guest_email": "guest@tamam.hotel",
                    "room_number": room["number"],
                    "check_in": ci,
                    "check_out": co,
                    "status": "in_house",
                    "is_demo": True,
                }
            )
        else:
            add_booking(room["number"], ci, co, "in_house")

    # 2. Arriving today (checking in today, checking out in 2-5 days)
    arriving_rooms = available_rooms[in_house_count : in_house_count + arriving_count]
    for room in arriving_rooms:
        ci = today
        co = today + timedelta(days=rng.randint(2, 5))
        add_booking(room["number"], ci, co, "arriving")

    # 3. Departing today (checked in 2-5 days ago, checking out today — can share room with arriving)
    departing_pool = available_rooms[in_house_count : in_house_count + departing_count]
    for room in departing_pool:
        ci = today - timedelta(days=rng.randint(2, 5))
        co = today
        if can_book(room["number"], ci, co):
            add_booking(room["number"], ci, co, "departing")

    # 4. Upcoming reservations in the next 1-6 days on remaining or post-checkout rooms
    for room in available_rooms[in_house_count + arriving_count :]:
        if len([r for r in reservations if r["status"] == "upcoming"]) >= upcoming_count:
            break
        ci = today + timedelta(days=rng.randint(1, 4))
        co = ci + timedelta(days=rng.randint(2, 4))
        if can_book(room["number"], ci, co):
            add_booking(room["number"], ci, co, "upcoming")

    return reservations


def _generate_staff(
    rng: random.Random,
    demo_users: dict[str, str],
) -> list[dict[str, Any]]:
    """Generate ~25 staff across all departments, linking existing demo accounts by email."""
    staff_specs = [
        # Demo-linked accounts
        ("Nadia Al Hashimi", "manager@tamam.hotel", "front_desk", "duty_manager", ["ar", "en"]),
        ("Tariq Hassan", "housekeeping@tamam.hotel", "housekeeping", "attendant", ["ar", "en", "ur"]),
        ("Omar Farooq", "engineering@tamam.hotel", "engineering", "technician", ["ar", "en", "hi"]),
        # Front desk (4 more = 5 total)
        ("Amina Al Qasimi", "amina.fd@example.com", "front_desk", "receptionist", ["ar", "en"]),
        ("Liza Santos", "liza.fd@example.com", "front_desk", "receptionist", ["en", "tl"]),
        ("Rami Khoury", "rami.fd@example.com", "front_desk", "concierge", ["ar", "en"]),
        ("Priya Nair", "priya.fd@example.com", "front_desk", "receptionist", ["en", "hi", "ml"]),
        # Housekeeping (5 more = 6 total)
        ("Grace Mendoza", "grace.hk@example.com", "housekeeping", "supervisor", ["en", "tl"]),
        ("Suresh Kumar", "suresh.hk@example.com", "housekeeping", "attendant", ["hi", "en"]),
        ("Fatima Zahra", "fatima.hk@example.com", "housekeeping", "attendant", ["ar", "en"]),
        ("Mark Villanueva", "mark.hk@example.com", "housekeeping", "attendant", ["en", "tl"]),
        ("Deepa Menon", "deepa.hk@example.com", "housekeeping", "attendant", ["ml", "en", "hi"]),
        # Engineering (4 more = 5 total)
        ("Bilal Ahmed", "bilal.eng@example.com", "engineering", "supervisor", ["ur", "en", "ar"]),
        ("Ravi Verma", "ravi.eng@example.com", "engineering", "technician", ["hi", "en"]),
        ("Carlo Reyes", "carlo.eng@example.com", "engineering", "technician", ["en", "tl"]),
        ("Arun Thomas", "arun.eng@example.com", "engineering", "technician", ["ml", "en"]),
        # F&B (5 total)
        ("Ziad Mansour", "ziad.fnb@example.com", "fnb", "supervisor", ["ar", "en"]),
        ("Maria Cruz", "maria.fnb@example.com", "fnb", "server", ["tl", "en"]),
        ("Karim Haddad", "karim.fnb@example.com", "fnb", "server", ["ar", "en"]),
        ("Nikhil Joshi", "nikhil.fnb@example.com", "fnb", "server", ["hi", "en"]),
        ("Anju Mathew", "anju.fnb@example.com", "fnb", "server", ["ml", "en"]),
        # Security (4 total)
        ("Rashid Al Blooshi", "rashid.sec@example.com", "security", "supervisor", ["ar", "en"]),
        ("Imran Khan", "imran.sec@example.com", "security", "officer", ["ur", "en", "hi"]),
        ("Jijo Varghese", "jijo.sec@example.com", "security", "officer", ["ml", "en"]),
        ("Dennis Bautista", "dennis.sec@example.com", "security", "officer", ["tl", "en"]),
    ]

    staff: list[dict[str, Any]] = []
    for name, email, dept, role, langs in staff_specs:
        # Ensure deterministic language list from allowed set
        clean_langs = [lang for lang in langs if lang in STAFF_LANGUAGES]
        if not clean_langs:
            clean_langs = [rng.choice(STAFF_LANGUAGES)]
        staff.append(
            {
                "name": name,
                "email": email,
                "department": dept,
                "role": role,
                "languages": clean_langs,
                "user_id": demo_users.get(email),
                "sim_behavior": "off",
            }
        )
    return staff


def _generate_shifts(now: datetime, staff: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Assign morning, evening, and night shifts for today + next 2 days across all depts."""
    today = now.date()
    shift_names = ("morning", "evening", "night")
    departments = ("front_desk", "housekeeping", "engineering", "fnb", "security")
    by_dept: dict[str, list[dict[str, Any]]] = {d: [] for d in departments}
    for member in staff:
        if member["department"] in by_dept:
            by_dept[member["department"]].append(member)

    shifts: list[dict[str, Any]] = []
    for day_offset in range(3):
        shift_date = (today + timedelta(days=day_offset)).isoformat()
        for shift_idx, shift_name in enumerate(shift_names):
            for dept in departments:
                members = by_dept[dept]
                assigned = members[(day_offset + shift_idx) % len(members)]
                shifts.append(
                    {
                        "date": shift_date,
                        "shift": shift_name,
                        "department": dept,
                        "staff_name": assigned["name"],
                        "staff_email": assigned["email"],
                    }
                )
    return shifts


def _generate_restaurants() -> list[dict[str, Any]]:
    """Create 3 dining outlets plus in-room dining."""
    return [
        {
            "slug": "al-majlis",
            "name": "Al Majlis All-Day Dining",
            "cuisine": "all_day_dining",
            "open_hour": 6,
            "open_minute": 30,
            "close_hour": 23,
            "close_minute": 0,
            "capacity": 80,
        },
        {
            "slug": "cedar-saffron",
            "name": "Cedar & Saffron",
            "cuisine": "lebanese",
            "open_hour": 12,
            "open_minute": 0,
            "close_hour": 23,
            "close_minute": 30,
            "capacity": 50,
        },
        {
            "slug": "skyline-grill",
            "name": "Skyline Rooftop Grill",
            "cuisine": "rooftop_grill",
            "open_hour": 18,
            "open_minute": 0,
            "close_hour": 23,
            "close_minute": 30,
            "capacity": 40,
        },
        {
            "slug": "in-room-dining",
            "name": "In-Room Dining",
            "cuisine": "in_room_dining",
            "open_hour": 0,
            "open_minute": 0,
            "close_hour": 23,
            "close_minute": 30,
            "capacity": 30,
        },
    ]


def _generate_slots(
    rng: random.Random,
    now: datetime,
    restaurants: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Generate 30-minute dining slots for today + next 3 days; tonight 20:00 full at Skyline."""
    today = now.date()
    today_iso = today.isoformat()
    slots: list[dict[str, Any]] = []

    for day_offset in range(4):
        slot_date = today + timedelta(days=day_offset)
        slot_date_iso = slot_date.isoformat()

        for outlet in restaurants:
            current_dt = datetime.combine(
                slot_date,
                time(outlet["open_hour"], outlet["open_minute"]),
                tzinfo=UTC,
            )
            end_dt = datetime.combine(
                slot_date,
                time(outlet["close_hour"], outlet["close_minute"]),
                tzinfo=UTC,
            )

            while current_dt <= end_dt:
                time_str = current_dt.strftime("%H:%M")
                cap = outlet["capacity"]
                if slot_date_iso == today_iso and outlet["slug"] == "skyline-grill" and time_str == "20:00":
                    booked = cap
                else:
                    booked = rng.randint(0, max(1, cap // 2))

                slots.append(
                    {
                        "restaurant_slug": outlet["slug"],
                        "restaurant_name": outlet["name"],
                        "date": slot_date_iso,
                        "time": time_str,
                        "starts_at": current_dt,
                        "capacity": cap,
                        "booked": booked,
                    }
                )
                current_dt += timedelta(minutes=30)

    return slots


def _generate_inventory() -> list[dict[str, Any]]:
    """Generate housekeeping/guest-request inventory with one low item and one zero-stock item."""
    return [
        {"sku": "TWL-BATH", "name": "Bath Towels", "category": "linens", "stock": 320, "min_threshold": 80, "unit": "pcs", "substitutes": ["Hand Towels"]},
        {"sku": "TWL-HAND", "name": "Hand Towels", "category": "linens", "stock": 260, "min_threshold": 60, "unit": "pcs", "substitutes": ["Bath Towels"]},
        {"sku": "PLW-STD", "name": "Standard Pillows", "category": "bedding", "stock": 140, "min_threshold": 40, "unit": "pcs", "substitutes": []},
        {"sku": "PLW-HYPO", "name": "Hypoallergenic Pillows", "category": "bedding", "stock": 0, "min_threshold": 15, "unit": "pcs", "substitutes": ["Standard Pillows"]},
        {"sku": "RBE-PLSH", "name": "Plush Bathrobes", "category": "linens", "stock": 4, "min_threshold": 20, "unit": "pcs", "substitutes": ["Bath Towels"]},
        {"sku": "TLT-KIT", "name": "Luxury Toiletries Kit", "category": "amenities", "stock": 210, "min_threshold": 50, "unit": "sets", "substitutes": []},
        {"sku": "SLP-SPA", "name": "Spa Slippers", "category": "amenities", "stock": 185, "min_threshold": 50, "unit": "pairs", "substitutes": []},
        {"sku": "DNT-KIT", "name": "Dental Kits", "category": "amenities", "stock": 150, "min_threshold": 40, "unit": "pcs", "substitutes": []},
        {"sku": "ADP-UNV", "name": "Universal Travel Adapters", "category": "electronics", "stock": 28, "min_threshold": 10, "unit": "pcs", "substitutes": []},
        {"sku": "CRB-INF", "name": "Infant Cribs", "category": "furniture", "stock": 12, "min_threshold": 4, "unit": "pcs", "substitutes": []},
    ]


async def _ensure_sandbox_indexes(db: AsyncDatabase) -> None:
    """Create indexes for all sandbox collections."""
    await db["rooms"].create_index("number", unique=True)
    await db["rooms"].create_index([("floor", 1), ("status", 1)])
    await db["guests"].create_index("email", unique=True)
    await db["reservations"].create_index([("room_number", 1), ("check_in", 1), ("check_out", 1)])
    await db["reservations"].create_index("status")
    await db["staff"].create_index("email", unique=True)
    await db["staff"].create_index("department")
    await db["shifts"].create_index([("date", 1), ("shift", 1), ("department", 1)])
    await db["restaurants"].create_index("slug", unique=True)
    await db["slots"].create_index([("restaurant_slug", 1), ("date", 1), ("time", 1)], unique=True)
    await db["inventory"].create_index("sku", unique=True)
    await db["tasks"].create_index([("status", 1), ("department", 1), ("created_at", -1)])
    await db["tasks"].create_index("assigned_to")
    await db["tasks"].create_index("guest_id")
    await db["audit_events"].create_index([("task_id", 1), ("timestamp", -1)])
    await db["audit_events"].create_index([("action", 1), ("timestamp", -1)])
    await db["chat_messages"].create_index([("guest_id", 1), ("created_at", 1)])
    await db["agent_runs"].create_index([("created_at", -1)])
    await db["agent_runs"].create_index("guest_id")
    await db["approvals"].create_index([("status", 1), ("created_at", -1)])
    await db["security_events"].create_index([("created_at", -1)])
    await db["alerts"].create_index([("acknowledged", 1), ("created_at", -1)])
    await db["translations"].create_index([("task_id", 1), ("created_at", -1)])
    await db["reservations"].create_index("booking_code", unique=True, sparse=True)


async def reset_sandbox_data(db: AsyncDatabase) -> dict[str, Any]:
    """Wipe and deterministically recreate all sandbox collections without touching users."""
    rng = random.Random(SANDBOX_SEED)
    now = datetime.now(UTC)

    # Read existing demo staff/manager users by email (read-only on users collection).
    demo_users: dict[str, str] = {}
    async for user_doc in db["users"].find(
        {"role": {"$in": ["staff", "manager"]}},
        {"_id": 1, "email": 1},
    ):
        demo_users[user_doc["email"]] = str(user_doc["_id"])

    rooms = _generate_rooms(rng)
    guests = _generate_guests(rng)
    reservations = _generate_reservations(rng, now, rooms, guests)
    staff = _generate_staff(rng, demo_users)
    shifts = _generate_shifts(now, staff)
    restaurants = _generate_restaurants()
    slots = _generate_slots(rng, now, restaurants)
    inventory = _generate_inventory()

    payloads: dict[str, list[dict[str, Any]]] = {
        "rooms": rooms,
        "guests": guests,
        "reservations": reservations,
        "staff": staff,
        "shifts": shifts,
        "restaurants": restaurants,
        "slots": slots,
        "inventory": inventory,
    }

    for name in SANDBOX_COLLECTIONS:
        await db[name].delete_many({})
        if payloads[name]:
            await db[name].insert_many(payloads[name])

    # Clear operational task, audit, chat, agent run, and approval collections on sandbox reset.
    await db["tasks"].delete_many({})
    await db["audit_events"].delete_many({})
    await db["chat_messages"].delete_many({})
    await db["agent_runs"].delete_many({})
    await db["approvals"].delete_many({})
    await db["security_events"].delete_many({})
    await db["alerts"].delete_many({})
    await db["translations"].delete_many({})

    await _ensure_sandbox_indexes(db)

    last_reset = now.isoformat()
    await db["settings"].update_one(
        {"_id": "app_settings"},
        {"$set": {"sla_scale": 1.0}},
        upsert=True,
    )
    await db["sandbox_meta"].update_one(
        {"_id": "sandbox"},
        {"$set": {"hotel_name": HOTEL_NAME, "last_reset": last_reset}},
        upsert=True,
    )

    counts = {name: len(payloads[name]) for name in SANDBOX_COLLECTIONS}
    return {"hotel_name": HOTEL_NAME, "last_reset": last_reset, "counts": counts}
