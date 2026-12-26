"""MongoDB aggregation-backed manager analytics and reproducible drilldown queries."""

from datetime import UTC, datetime, timedelta
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.staff_service import is_staff_scheduled_now
from app.table_booking_service import _hotel_tz
from app.task_service import serialize_audit, serialize_task

METRIC_DEFINITIONS: dict[str, str] = {
    "requests.total": "Total tasks created in the selected time range.",
    "requests.open_now": "Tasks currently in open, queued, assigned, or acknowledged status.",
    "requests.completed": "Tasks created in the range that have reached completed status.",
    "response.created_to_assigned": "Minutes from task creation to first assignment.",
    "response.assigned_to_acknowledged": "Minutes from assignment to staff acknowledgement.",
    "response.acknowledged_to_completed": "Minutes from staff acknowledgement to completion.",
    "response.created_to_completed": "Total minutes from task creation to completion.",
    ("sla.breaches"): (
        "Tasks in range where an acknowledgement or completion deadline passed before the "
        "step finished."
    ),
    "sla.breach_rate": "Percentage of tasks in range that experienced an SLA breach.",
    ("sla.ack_on_time_pct"): (
        "Percentage of acknowledged tasks in range acknowledged at or before ack_due_at."
    ),
    ("sla.complete_on_time_pct"): (
        "Percentage of completed tasks in range completed at or before complete_due_at."
    ),
    "recovery.reminders": "Total SLA reminders sent on tasks in range.",
    "recovery.reassignments": "Total automatic reassignments triggered on tasks in range.",
    "recovery.escalations": "Tasks in range escalated to the duty manager.",
    ("recovery.recovered_without_manager"): (
        "Tasks in range that breached/needed recovery but completed without manager escalation."
    ),
    ("recovery.reopened_pct"): (
        "Percentage of completed/reopened tasks in range reopened by the guest."
    ),
    "verification.verified": "Tasks in range confirmed resolved by the guest.",
    ("verification.unconfirmed"): (
        "Tasks in range whose confirmation window expired without a guest reply."
    ),
    "verification.reopened": "Tasks in range currently reopened by the guest.",
    "verification.pending": "Completed tasks in range awaiting guest confirmation.",
    ("verification.verified_pct"): (
        "Percentage of verification-tracked tasks in range confirmed by the guest."
    ),
    "agent.tasks_created": "Tasks in range created by Tamam Agent v1.",
    "agent.approvals_requested": "Manager approval requests created in range.",
    "agent.approvals_approved": "Approval requests in range approved by a manager.",
    "agent.approvals_rejected": "Approval requests in range rejected by a manager.",
    "agent.emergencies_escalated": "Emergency escalations triggered in range.",
    "agent.injections_blocked": "Prompt-injection attempts blocked in range.",
    "agent.fallbacks_used": "Agent runs in range that used the safety fallback.",
    ("agent.median_latency_ms"): (
        "Median end-to-end latency in milliseconds across agent runs in range."
    ),
    ("agent.translation_approval_pct"): (
        "Percentage of reviewed translations in range rated thumbs-up."
    ),
}


def _range_start(range_key: str, now: datetime, zone: str | None) -> datetime | None:
    """Compute UTC lower bound for today (hotel local), 24h, 7d, or all."""
    if range_key == "today":
        local = now.astimezone(_hotel_tz(zone or "UTC"))
        return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    if range_key == "24h":
        return now - timedelta(hours=24)
    if range_key == "7d":
        return now - timedelta(days=7)
    return None


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _percentile(values: list[float], pct: float) -> float | None:
    """Compute linear-interpolated percentile or None for empty list."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 2)
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    frac = rank - low
    return round(ordered[low] + (ordered[high] - ordered[low]) * frac, 2)


def _pct(num: int, denom: int) -> float | None:
    """Safe percentage returning None on division by zero."""
    if denom == 0:
        return None
    return round((num / denom) * 100.0, 1)


def _is_task_breached(doc: dict[str, Any], now: datetime) -> bool:
    """Determine if a task breached either ack or completion SLA."""
    ack_due = _ensure_utc(doc.get("ack_due_at"))
    ack_at = _ensure_utc(doc.get("acknowledged_at"))
    comp_due = _ensure_utc(doc.get("complete_due_at"))
    comp_at = _ensure_utc(doc.get("completed_at"))
    status = doc.get("status")

    if ack_due is not None:
        if ack_at is not None and ack_at > ack_due:
            return True
        if ack_at is None and status in {"open", "queued", "assigned"} and now > ack_due:
            return True
    if comp_due is not None:
        if comp_at is not None and comp_at > comp_due:
            return True
        if comp_at is None and status == "acknowledged" and now > comp_due:
            return True
    return False


def _metric_obj(metric_id: str, value: Any, **extra: Any) -> dict[str, Any]:
    """Attach metric id and plain-English definition to a metric payload."""
    return {
        "metric": metric_id,
        "value": value,
        "definition": METRIC_DEFINITIONS.get(metric_id, ""),
        **extra,
    }


def _current_utc_shift(now: datetime) -> str:
    hour = now.hour
    if 6 <= hour < 14:
        return "morning"
    if 14 <= hour < 22:
        return "evening"
    return "night"


async def compute_analytics(
    db: AsyncDatabase, range_key: str, zone: str | None = None
) -> dict[str, Any]:
    """Compute full manager analytics using MongoDB aggregations and exact drilldown rules."""
    now = datetime.now(UTC)
    start = _range_start(range_key, now, zone)
    task_match: dict[str, Any] = {"created_at": {"$gte": start}} if start else {}
    ts_match: dict[str, Any] = {"timestamp": {"$gte": start}} if start else {}
    created_match: dict[str, Any] = {"created_at": {"$gte": start}} if start else {}

    # Aggregation 1: status, department, source breakdowns on tasks in range.
    status_cursor = await db["tasks"].aggregate(
        [{"$match": task_match}, {"$group": {"_id": "$status", "count": {"$sum": 1}}}]
    )
    status_agg = await status_cursor.to_list(length=20)
    dept_cursor = await db["tasks"].aggregate(
        [{"$match": task_match}, {"$group": {"_id": "$department", "count": {"$sum": 1}}}]
    )
    dept_agg = await dept_cursor.to_list(length=20)
    source_cursor = await db["tasks"].aggregate(
        [{"$match": task_match}, {"$group": {"_id": "$source", "count": {"$sum": 1}}}]
    )
    source_agg = await source_cursor.to_list(length=20)

    by_status = {row["_id"]: row["count"] for row in status_agg if row["_id"]}
    by_department = {row["_id"]: row["count"] for row in dept_agg if row["_id"]}
    by_source = {row["_id"]: row["count"] for row in source_agg if row["_id"]}

    open_now_count = await db["tasks"].count_documents(
        {"status": {"$in": ["open", "queued", "assigned", "acknowledged"]}}
    )

    tasks_in_range = await db["tasks"].find(task_match).to_list(length=5000)
    total_tasks = len(tasks_in_range)
    completed_tasks = sum(1 for t in tasks_in_range if t.get("status") == "completed")

    # Response times & SLA
    c_to_a: list[float] = []
    a_to_ack: list[float] = []
    ack_to_c: list[float] = []
    c_to_c: list[float] = []
    breaches = 0
    ack_on_time = 0
    ack_total = 0
    comp_on_time = 0
    comp_sla_total = 0
    reminders_sum = 0
    reassignments_sum = 0
    escalations_count = 0
    recovered_without_mgr = 0
    reopened_count = 0
    ver_counts = {"confirmed": 0, "unconfirmed": 0, "reopened": 0, "pending": 0}

    for t in tasks_in_range:
        ca = _ensure_utc(t.get("created_at"))
        aa = _ensure_utc(t.get("assigned_at"))
        acka = _ensure_utc(t.get("acknowledged_at"))
        compa = _ensure_utc(t.get("completed_at"))
        ack_due = _ensure_utc(t.get("ack_due_at"))
        comp_due = _ensure_utc(t.get("complete_due_at"))

        if ca and aa:
            c_to_a.append(max(0.0, (aa - ca).total_seconds() / 60.0))
        if aa and acka:
            a_to_ack.append(max(0.0, (acka - aa).total_seconds() / 60.0))
        if acka and compa:
            ack_to_c.append(max(0.0, (compa - acka).total_seconds() / 60.0))
        if ca and compa:
            c_to_c.append(max(0.0, (compa - ca).total_seconds() / 60.0))

        breached = _is_task_breached(t, now)
        if breached:
            breaches += 1

        if acka and ack_due:
            ack_total += 1
            if acka <= ack_due:
                ack_on_time += 1

        if compa and comp_due:
            comp_sla_total += 1
            if compa <= comp_due:
                comp_on_time += 1

        reminders_sum += int(t.get("reminders", 0))
        reassignments_sum += int(t.get("reassign_count", 0))
        if t.get("escalated"):
            escalations_count += 1
        if breached and t.get("status") == "completed" and not t.get("escalated"):
            recovered_without_mgr += 1
        if int(t.get("reopen_count", 0)) > 0:
            reopened_count += 1

        ver = t.get("verification")
        if ver in ver_counts:
            ver_counts[ver] += 1

    ver_total = sum(ver_counts.values())
    reopen_denom = sum(
        1
        for task in tasks_in_range
        if task.get("status") == "completed" or task.get("reopen_count", 0) > 0
    )

    # Agent & safety metrics
    agent_tasks = sum(1 for t in tasks_in_range if t.get("source") == "agent")
    approvals_req = await db["approvals"].count_documents(created_match)
    approvals_app = await db["approvals"].count_documents({**created_match, "status": "approved"})
    approvals_rej = await db["approvals"].count_documents({**created_match, "status": "rejected"})
    emergencies = await db["audit_events"].count_documents(
        {**ts_match, "action": "emergency.escalated"}
    )
    injections = await db["security_events"].count_documents(created_match)

    runs = (
        await db["agent_runs"]
        .find(created_match, {"latency_ms": 1, "fallback_used": 1})
        .to_list(length=5000)
    )
    fallbacks = sum(1 for r in runs if r.get("fallback_used"))
    latencies = [
        float(r["latency_ms"]) for r in runs if isinstance(r.get("latency_ms"), (int, float))
    ]

    trans_reviewed = await db["translations"].count_documents(
        {**created_match, "rating": {"$in": ["up", "down"]}}
    )
    trans_up = await db["translations"].count_documents({**created_match, "rating": "up"})

    sim_events = await db["audit_events"].count_documents(
        {**ts_match, "actor.type": "simulated_staff"}
    )

    # Tasks per hour for the last 24 hours (hotel local labels)
    last_24h_start = (now - timedelta(hours=23)).replace(minute=0, second=0, microsecond=0)
    hourly_docs = (
        await db["tasks"]
        .find({"created_at": {"$gte": last_24h_start}}, {"created_at": 1})
        .to_list(length=5000)
    )
    hour_buckets: dict[str, int] = {}
    for offset in range(24):
        bucket_utc = last_24h_start + timedelta(hours=offset)
        key = bucket_utc.strftime("%Y-%m-%dT%H")
        hour_buckets[key] = 0
    for doc in hourly_docs:
        ca = _ensure_utc(doc.get("created_at"))
        if ca:
            key = ca.strftime("%Y-%m-%dT%H")
            if key in hour_buckets:
                hour_buckets[key] += 1

    tasks_per_hour = []
    for offset in range(24):
        bucket_utc = last_24h_start + timedelta(hours=offset)
        key = bucket_utc.strftime("%Y-%m-%dT%H")
        local_hour = bucket_utc.astimezone(_hotel_tz(zone or "UTC")).strftime("%H:%M")
        tasks_per_hour.append(
            {
                "hour_key": key,
                "label": local_hour,
                "count": hour_buckets[key],
            }
        )

    # Workload per staff & department
    today_iso = now.date().isoformat()
    shift_name = _current_utc_shift(now)
    on_shift_emails = {
        doc["staff_email"]
        async for doc in db["shifts"].find({"date": today_iso, "shift": shift_name})
    }
    staff_docs = (
        await db["staff"].find({}).sort([("department", 1), ("name", 1)]).to_list(length=200)
    )
    active_tasks = (
        await db["tasks"]
        .find(
            {"status": {"$in": ["open", "queued", "assigned", "acknowledged"]}},
            {"assigned_to": 1, "department": 1},
        )
        .to_list(length=5000)
    )

    staff_workload = []
    dept_workload_map: dict[str, dict[str, Any]] = {}

    for s in staff_docs:
        sid = str(s["_id"])
        dept = s["department"]
        open_cnt = sum(1 for t in active_tasks if t.get("assigned_to") == sid)
        comp_cnt = sum(
            1
            for t in tasks_in_range
            if t.get("assigned_to") == sid and t.get("status") == "completed"
        )
        ack_mins = [
            max(
                0.0,
                (_ensure_utc(t["acknowledged_at"]) - _ensure_utc(t["assigned_at"])).total_seconds()
                / 60.0,
            )
            for t in tasks_in_range
            if t.get("assigned_to") == sid and t.get("assigned_at") and t.get("acknowledged_at")
        ]
        comp_mins = [
            max(
                0.0,
                (
                    _ensure_utc(t["completed_at"])
                    - _ensure_utc(t.get("acknowledged_at") or t["created_at"])
                ).total_seconds()
                / 60.0,
            )
            for t in tasks_in_range
            if t.get("assigned_to") == sid and t.get("completed_at")
        ]
        reminders_needed = sum(
            int(t.get("reminders", 0)) for t in tasks_in_range if t.get("assigned_to") == sid
        )
        guest_issues = sum(
            1
            for t in tasks_in_range
            if t.get("assigned_to") == sid
            and (t.get("reopened_by_guest") or int(t.get("reopen_count", 0)) > 0)
        )
        toggle = s.get("shift_toggle")
        on_shift = s.get("active", True) and (
            toggle == "started"
            or (toggle is None and is_staff_scheduled_now(s, on_shift_emails, now))
        )
        staff_workload.append(
            {
                "staff_id": sid,
                "name": s["name"],
                "department": dept,
                "open_tasks": open_cnt,
                "completed_in_range": comp_cnt,
                "median_ack_min": _percentile(ack_mins, 50),
                "median_complete_min": _percentile(comp_mins, 50),
                "reminders_needed": reminders_needed,
                "guest_reported_issues": guest_issues,
                "on_shift_now": on_shift,
            }
        )

        if dept not in dept_workload_map:
            dept_workload_map[dept] = {
                "department": dept,
                "open_tasks": 0,
                "completed_in_range": 0,
                "ack_mins": [],
                "on_shift_now": 0,
            }
        if on_shift:
            dept_workload_map[dept]["on_shift_now"] += 1

    for t in active_tasks:
        d = t.get("department")
        if d in dept_workload_map:
            dept_workload_map[d]["open_tasks"] += 1
    for t in tasks_in_range:
        d = t.get("department")
        if d in dept_workload_map:
            if t.get("status") == "completed":
                dept_workload_map[d]["completed_in_range"] += 1
            if t.get("assigned_at") and t.get("acknowledged_at"):
                dept_workload_map[d]["ack_mins"].append(
                    max(
                        0.0,
                        (
                            _ensure_utc(t["acknowledged_at"]) - _ensure_utc(t["assigned_at"])
                        ).total_seconds()
                        / 60.0,
                    )
                )

    dept_workload = [
        {
            "department": d["department"],
            "open_tasks": d["open_tasks"],
            "completed_in_range": d["completed_in_range"],
            "median_ack_min": _percentile(d["ack_mins"], 50),
            "on_shift_now": d["on_shift_now"],
        }
        for d in dept_workload_map.values()
    ]

    return {
        "range": range_key,
        "includes_simulation": sim_events > 0,
        "requests": {
            "total": _metric_obj("requests.total", total_tasks),
            "open_now": _metric_obj("requests.open_now", open_now_count),
            "completed": _metric_obj("requests.completed", completed_tasks),
            "by_status": by_status,
            "by_department": by_department,
            "by_source": by_source,
        },
        "response_times": {
            "created_to_assigned": _metric_obj(
                "response.created_to_assigned",
                _percentile(c_to_a, 50),
                p90=_percentile(c_to_a, 90),
                count=len(c_to_a),
            ),
            "assigned_to_acknowledged": _metric_obj(
                "response.assigned_to_acknowledged",
                _percentile(a_to_ack, 50),
                p90=_percentile(a_to_ack, 90),
                count=len(a_to_ack),
            ),
            "acknowledged_to_completed": _metric_obj(
                "response.acknowledged_to_completed",
                _percentile(ack_to_c, 50),
                p90=_percentile(ack_to_c, 90),
                count=len(ack_to_c),
            ),
            "created_to_completed": _metric_obj(
                "response.created_to_completed",
                _percentile(c_to_c, 50),
                p90=_percentile(c_to_c, 90),
                count=len(c_to_c),
            ),
        },
        "sla": {
            "breaches": _metric_obj("sla.breaches", breaches),
            "breach_rate": _metric_obj("sla.breach_rate", _pct(breaches, total_tasks)),
            "ack_on_time_pct": _metric_obj("sla.ack_on_time_pct", _pct(ack_on_time, ack_total)),
            "complete_on_time_pct": _metric_obj(
                "sla.complete_on_time_pct", _pct(comp_on_time, comp_sla_total)
            ),
        },
        "recovery": {
            "reminders": _metric_obj("recovery.reminders", reminders_sum),
            "reassignments": _metric_obj("recovery.reassignments", reassignments_sum),
            "escalations": _metric_obj("recovery.escalations", escalations_count),
            "recovered_without_manager": _metric_obj(
                "recovery.recovered_without_manager", recovered_without_mgr
            ),
            "reopened_pct": _metric_obj(
                "recovery.reopened_pct", _pct(reopened_count, reopen_denom)
            ),
            "verification": {
                "verified": _metric_obj("verification.verified", ver_counts["confirmed"]),
                "unconfirmed": _metric_obj("verification.unconfirmed", ver_counts["unconfirmed"]),
                "reopened": _metric_obj("verification.reopened", ver_counts["reopened"]),
                "pending": _metric_obj("verification.pending", ver_counts["pending"]),
                "verified_pct": _metric_obj(
                    "verification.verified_pct", _pct(ver_counts["confirmed"], ver_total)
                ),
            },
        },
        "agent": {
            "tasks_created": _metric_obj("agent.tasks_created", agent_tasks),
            "approvals_requested": _metric_obj("agent.approvals_requested", approvals_req),
            "approvals_approved": _metric_obj("agent.approvals_approved", approvals_app),
            "approvals_rejected": _metric_obj("agent.approvals_rejected", approvals_rej),
            "emergencies_escalated": _metric_obj("agent.emergencies_escalated", emergencies),
            "injections_blocked": _metric_obj("agent.injections_blocked", injections),
            "fallbacks_used": _metric_obj("agent.fallbacks_used", fallbacks),
            "median_latency_ms": _metric_obj("agent.median_latency_ms", _percentile(latencies, 50)),
            "translation_approval_pct": _metric_obj(
                "agent.translation_approval_pct", _pct(trans_up, trans_reviewed)
            ),
        },
        "workload": {
            "by_staff": staff_workload,
            "by_department": dept_workload,
        },
        "tasks_per_hour": tasks_per_hour,
    }


async def get_metric_drilldown(
    db: AsyncDatabase,
    *,
    metric: str,
    range_key: str,
    zone: str | None = None,
) -> dict[str, Any]:
    """Return the exact tasks or events behind any analytics metric."""
    now = datetime.now(UTC)
    start = _range_start(range_key, now, zone)
    task_match: dict[str, Any] = {"created_at": {"$gte": start}} if start else {}
    ts_match: dict[str, Any] = {"timestamp": {"$gte": start}} if start else {}
    created_match: dict[str, Any] = {"created_at": {"$gte": start}} if start else {}

    def serialize_simple(doc: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in doc.items():
            if k == "_id":
                out["id"] = str(v)
            elif isinstance(v, datetime):
                out[k] = v.isoformat()
            else:
                out[k] = v
        return out

    # These two overview cards have their own windows, independent of the task range.
    if metric in {"feedback.average_rating", "dining.covers_today"}:
        if metric == "feedback.average_rating":
            kind, field = "feedback_requests", "overall_rating"
            query = {"status": "submitted", field: {"$gt": 0}}
            definition = "All submitted guest ratings."
        else:
            from app.table_booking_service import COVER_KPI_STATUSES

            kind, field = "table_bookings", "party_size"
            query = {
                "date": now.astimezone(_hotel_tz(zone or "UTC")).date().isoformat(),
                "status": {"$in": list(COVER_KPI_STATUSES)},
            }
            definition = "Covers in confirmed, seated and completed bookings today."
        items = []
        async for doc in db[kind].find(query, {field: 1, "created_at": 1, "status": 1}):
            row = serialize_simple(doc)
            row["title"] = (
                f"Rating {doc[field]}/5" if kind == "feedback_requests" else f"{doc[field]} covers"
            )
            items.append(row)
        return {"metric": metric, "kind": kind, "definition": definition, "items": items}

    # Event/approval/run/security/translation drilldowns
    if metric == "agent.approvals_requested":
        docs = await db["approvals"].find(created_match).sort("created_at", -1).to_list(length=200)
        return {
            "metric": metric,
            "definition": METRIC_DEFINITIONS.get(metric, ""),
            "kind": "approvals",
            "items": [serialize_simple(d) for d in docs],
        }
    if metric == "agent.approvals_approved":
        docs = (
            await db["approvals"]
            .find({**created_match, "status": "approved"})
            .sort("created_at", -1)
            .to_list(length=200)
        )
        return {
            "metric": metric,
            "definition": METRIC_DEFINITIONS.get(metric, ""),
            "kind": "approvals",
            "items": [serialize_simple(d) for d in docs],
        }
    if metric == "agent.approvals_rejected":
        docs = (
            await db["approvals"]
            .find({**created_match, "status": "rejected"})
            .sort("created_at", -1)
            .to_list(length=200)
        )
        return {
            "metric": metric,
            "definition": METRIC_DEFINITIONS.get(metric, ""),
            "kind": "approvals",
            "items": [serialize_simple(d) for d in docs],
        }
    if metric == "agent.emergencies_escalated":
        docs = (
            await db["audit_events"]
            .find({**ts_match, "action": "emergency.escalated"})
            .sort("timestamp", -1)
            .to_list(length=200)
        )
        return {
            "metric": metric,
            "definition": METRIC_DEFINITIONS.get(metric, ""),
            "kind": "events",
            "items": [serialize_audit(d) for d in docs],
        }
    if metric == "agent.injections_blocked":
        docs = (
            await db["security_events"]
            .find(created_match)
            .sort("created_at", -1)
            .to_list(length=200)
        )
        return {
            "metric": metric,
            "definition": METRIC_DEFINITIONS.get(metric, ""),
            "kind": "security_events",
            "items": [serialize_simple(d) for d in docs],
        }
    if metric in {"agent.fallbacks_used", "agent.median_latency_ms"}:
        q = (
            {**created_match, "fallback_used": True}
            if metric == "agent.fallbacks_used"
            else created_match
        )
        docs = await db["agent_runs"].find(q).sort("created_at", -1).to_list(length=200)
        return {
            "metric": metric,
            "definition": METRIC_DEFINITIONS.get(metric, ""),
            "kind": "agent_runs",
            "items": [serialize_simple(d) for d in docs],
        }
    if metric == "agent.translation_approval_pct":
        docs = (
            await db["translations"]
            .find({**created_match, "rating": {"$in": ["up", "down"]}})
            .sort("created_at", -1)
            .to_list(length=200)
        )
        return {
            "metric": metric,
            "definition": METRIC_DEFINITIONS.get(metric, ""),
            "kind": "translations",
            "items": [serialize_simple(d) for d in docs],
        }

    # Task-based drilldowns
    if metric == "requests.open_now":
        docs = (
            await db["tasks"]
            .find({"status": {"$in": ["open", "queued", "assigned", "acknowledged"]}})
            .sort("created_at", -1)
            .to_list(length=500)
        )
        return {
            "metric": metric,
            "definition": METRIC_DEFINITIONS.get(metric, ""),
            "kind": "tasks",
            "items": [serialize_task(d) for d in docs],
        }

    if metric.startswith("hour."):
        hour_key = metric.split(".", 1)[1]
        bucket_start = datetime.strptime(hour_key, "%Y-%m-%dT%H").replace(tzinfo=UTC)
        bucket_end = bucket_start + timedelta(hours=1)
        docs = (
            await db["tasks"]
            .find({"created_at": {"$gte": bucket_start, "$lt": bucket_end}})
            .sort("created_at", -1)
            .to_list(length=500)
        )
        return {
            "metric": metric,
            "definition": f"Tasks created during {hour_key} UTC.",
            "kind": "tasks",
            "items": [serialize_task(d) for d in docs],
        }

    if metric.startswith("staff."):
        staff_id = metric.split(".", 1)[1]
        docs = (
            await db["tasks"]
            .find({**task_match, "assigned_to": staff_id})
            .sort("created_at", -1)
            .to_list(length=500)
        )
        return {
            "metric": metric,
            "definition": "Tasks assigned to this staff member.",
            "kind": "tasks",
            "items": [serialize_task(d) for d in docs],
        }

    all_tasks = await db["tasks"].find(task_match).sort("created_at", -1).to_list(length=5000)
    matched: list[dict[str, Any]] = []

    if metric == "requests.total":
        matched = all_tasks
    elif metric == "requests.completed":
        matched = [t for t in all_tasks if t.get("status") == "completed"]
    elif metric.startswith("status."):
        target = metric.split(".", 1)[1]
        matched = [t for t in all_tasks if t.get("status") == target]
    elif metric.startswith("department."):
        target = metric.split(".", 1)[1]
        matched = [t for t in all_tasks if t.get("department") == target]
    elif metric.startswith("source."):
        target = metric.split(".", 1)[1]
        matched = [t for t in all_tasks if t.get("source") == target]
    elif metric == "response.created_to_assigned":
        matched = [t for t in all_tasks if t.get("created_at") and t.get("assigned_at")]
    elif metric == "response.assigned_to_acknowledged":
        matched = [t for t in all_tasks if t.get("assigned_at") and t.get("acknowledged_at")]
    elif metric == "response.acknowledged_to_completed":
        matched = [t for t in all_tasks if t.get("acknowledged_at") and t.get("completed_at")]
    elif metric == "response.created_to_completed":
        matched = [t for t in all_tasks if t.get("created_at") and t.get("completed_at")]
    elif metric in {"sla.breaches", "sla.breach_rate"}:
        matched = [t for t in all_tasks if _is_task_breached(t, now)]
    elif metric == "sla.ack_on_time_pct":
        matched = [
            t
            for t in all_tasks
            if t.get("acknowledged_at")
            and t.get("ack_due_at")
            and _ensure_utc(t["acknowledged_at"]) <= _ensure_utc(t["ack_due_at"])
        ]
    elif metric == "sla.complete_on_time_pct":
        matched = [
            t
            for t in all_tasks
            if t.get("completed_at")
            and t.get("complete_due_at")
            and _ensure_utc(t["completed_at"]) <= _ensure_utc(t["complete_due_at"])
        ]
    elif metric == "recovery.reminders":
        matched = [t for t in all_tasks if int(t.get("reminders", 0)) > 0]
    elif metric == "recovery.reassignments":
        matched = [t for t in all_tasks if int(t.get("reassign_count", 0)) > 0]
    elif metric == "recovery.escalations":
        matched = [t for t in all_tasks if t.get("escalated")]
    elif metric == "recovery.recovered_without_manager":
        matched = [
            t
            for t in all_tasks
            if _is_task_breached(t, now)
            and t.get("status") == "completed"
            and not t.get("escalated")
        ]
    elif metric == "recovery.reopened_pct":
        matched = [t for t in all_tasks if int(t.get("reopen_count", 0)) > 0]
    elif metric == "verification.verified" or metric == "verification.verified_pct":
        matched = [t for t in all_tasks if t.get("verification") == "confirmed"]
    elif metric == "verification.unconfirmed":
        matched = [t for t in all_tasks if t.get("verification") == "unconfirmed"]
    elif metric == "verification.reopened":
        matched = [t for t in all_tasks if t.get("verification") == "reopened"]
    elif metric == "verification.pending":
        matched = [t for t in all_tasks if t.get("verification") == "pending"]
    elif metric == "agent.tasks_created":
        matched = [t for t in all_tasks if t.get("source") == "agent"]

    return {
        "metric": metric,
        "definition": METRIC_DEFINITIONS.get(metric, ""),
        "kind": "tasks",
        "items": [serialize_task(d) for d in matched],
    }
