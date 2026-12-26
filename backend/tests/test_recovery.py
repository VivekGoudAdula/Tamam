from datetime import timedelta

import pytest
from bson import ObjectId

from app.recovery import run_recovery_tick
from app.task_service import create_task_record, report_guest_issue
from app.tenant import tenant_db

pytestmark = pytest.mark.asyncio


async def member(db, name, toggle="started", languages=None, dept="housekeeping", sim="off"):
    return str(
        (
            await db["staff"].insert_one(
                dict(
                    name=name,
                    email=name + "@example.com",
                    shift_toggle=toggle,
                    active=True,
                    languages=languages or ["en"],
                    department=dept,
                    sim_behavior=sim,
                )
            )
        ).inserted_id
    )


async def task(db, guest=None, priority="normal"):
    record = await create_task_record(
        db,
        title="Deliver 2 towels",
        description="",
        department="housekeeping",
        priority=priority,
        guest_id=guest,
        room="401",
        created_by="agent",
        actor_id="agent",
        actor_role="agent",
        actor_type="agent",
        source="agent",
    )
    return {"_id": ObjectId(record["id"])}


async def test_workload(lab, scripted):
    db = lab.db
    other = tenant_db(lab.raw, str(ObjectId()))
    untouched = await task(other)
    guest = str((await db["reservations"].insert_one({"reply_language": "hi"})).inserted_id)
    await member(db, "Break", "on_break")
    await member(db, "Off", "ended")
    await member(db, "Wrong", dept="engineering")
    await member(db, "Unscheduled", None)
    a = await member(db, "A")
    b = await member(db, "B", languages=["hi"])
    for expected in [b, a, b, a, None]:
        q = await task(db, guest)
        await run_recovery_tick(db)
        row = await db["tasks"].find_one(q)
        assert row["assigned_to"] == expected
        if expected:
            audit = await db["audit_events"].find_one(
                {"task_id": str(q["_id"]), "action": "task.assigned"}
            )
            assert "active_tasks=" in audit["note"] and "language_match=" in audit["note"]
    assert row["status"] == "queued"
    urgent = await task(db, guest, "urgent")
    await run_recovery_tick(db)
    assert (await db["tasks"].find_one(urgent))["assigned_to"] == b
    assert await db["audit_events"].find_one({"action": "task.supervisor_notified"})
    await db["tasks"].update_one({"assigned_to": a}, {"$set": {"status": "completed"}})
    await run_recovery_tick(db)
    assert (await db["tasks"].find_one(q))["assigned_to"] == a
    assert (await other["tasks"].find_one(untouched))["status"] == "open"
    await run_recovery_tick(other)
    assert (await other["tasks"].find_one(untouched))["status"] == "queued"


@pytest.mark.parametrize("behavior", ["silent", "stuck", "false_completion", "normal"])
async def test_recovery(lab, behavior):
    db = lab.db
    await member(db, "A", sim=behavior)
    await member(db, "B", toggle="on_break")
    await member(db, "C", sim="silent")
    guest = str(ObjectId())
    q = await task(db, guest)

    async def tick(seconds):
        lab.clock.shift(timedelta(seconds=seconds))
        await run_recovery_tick(db)
        return await db["tasks"].find_one(q)

    assert (await tick(0))["assigned_to_name"] == "A"
    if behavior == "silent":
        assert (await tick(3600))["ack_reminded"]
        assert (await tick(1))["assigned_to_name"] == "C"
        await tick(3600)
        assert (await tick(1))["escalated"]
        assert await db["audit_events"].find_one({"action": "task.reassigned"})
    elif behavior == "stuck":
        assert (await tick(25))["status"] == "acknowledged"
        assert (await tick(7200))["complete_reminded"]
        assert (await tick(1))["escalated"]
    elif behavior == "false_completion":
        assert (await tick(5))["verification"] == "pending"
        await report_guest_issue(
            db, task_id=str(q["_id"]), guest_id=guest, note="Not resolved", actor_type="user"
        )
        row = await db["tasks"].find_one(q)
        assert row["verification"] == "reopened" and row["assigned_to_name"] == "C"
        assert await db["audit_events"].find_one({"action": "task.reopened"})
    else:
        await tick(25)
        assert (await tick(65))["verification"] == "pending"
        assert (await tick(610))["verification"] == "unconfirmed"
        assert await db["audit_events"].find_one({"action": "task.unconfirmed"})
