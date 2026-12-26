import { useCallback, useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Badge, Card, EmptyState, Modal, Skeleton, Table, Toast } from "../ui";
import { apiRequest } from "../../lib/api";
import { TaskBoardTab } from "./TaskBoardTab";

type RangeKey = "today" | "24h" | "7d" | "all";

interface MetricValue {
  metric: string;
  value: number | null;
  definition: string;
  p90?: number | null;
  count?: number;
}

interface AnalyticsData {
  range: RangeKey;
  includes_simulation: boolean;
  requests: {
    total: MetricValue;
    open_now: MetricValue;
    completed: MetricValue;
    by_status: Record<string, number>;
    by_department: Record<string, number>;
    by_source: Record<string, number>;
  };
  response_times: {
    created_to_assigned: MetricValue;
    assigned_to_acknowledged: MetricValue;
    acknowledged_to_completed: MetricValue;
    created_to_completed: MetricValue;
  };
  sla: {
    breaches: MetricValue;
    breach_rate: MetricValue;
    ack_on_time_pct: MetricValue;
    complete_on_time_pct: MetricValue;
  };
  recovery: {
    reminders: MetricValue;
    reassignments: MetricValue;
    escalations: MetricValue;
    recovered_without_manager: MetricValue;
    reopened_pct: MetricValue;
    verification: {
      verified: MetricValue;
      unconfirmed: MetricValue;
      reopened: MetricValue;
      pending: MetricValue;
      verified_pct: MetricValue;
    };
  };
  agent: {
    tasks_created: MetricValue;
    approvals_requested: MetricValue;
    approvals_approved: MetricValue;
    approvals_rejected: MetricValue;
    emergencies_escalated: MetricValue;
    injections_blocked: MetricValue;
    fallbacks_used: MetricValue;
    median_latency_ms: MetricValue;
    translation_approval_pct: MetricValue;
  };
  workload: {
    by_staff: {
      staff_id: string;
      name: string;
      department: string;
      open_tasks: number;
      completed_in_range: number;
      median_ack_min: number | null;
      median_complete_min?: number | null;
      reminders_needed?: number;
      guest_reported_issues?: number;
      on_shift_now: boolean;
    }[];
  };
  tasks_per_hour: { hour_key: string; label: string; count: number }[];
  covers_today?: number;
  feedback_kpis?: {
    average_rating: number | null;
    submitted_count: number;
    response_rate_pct: number;
  };
}

interface DrilldownResponse {
  metric: string;
  definition: string;
  kind: string;
  items: Record<string, unknown>[];
}

function fmtNum(value: number | null | undefined, suffix = ""): string {
  if (value === null || value === undefined) {
    return "–";
  }
  return `${value}${suffix}`;
}

function formatDrilldownTitle(metric: string, data: AnalyticsData | null): string {
  if (metric.startsWith("staff.")) {
    const staffId = metric.slice("staff.".length);
    const member = data?.workload.by_staff.find((s) => s.staff_id === staffId);
    return member ? `Staff Workload · ${member.name}` : "Staff Workload";
  }
  if (metric.startsWith("hour.")) {
    const hourKey = metric.slice("hour.".length);
    const bucket = data?.tasks_per_hour.find((h) => h.hour_key === hourKey);
    return bucket ? `Tasks Created · ${bucket.label}` : "Hourly Tasks";
  }
  const KNOWN_LABELS: Record<string, string> = {
    "requests.open_now": "Open Requests",
    "requests.total": "Total Requests",
    "requests.completed": "Completed Requests",
    "response_times.assigned_to_acknowledged": "Acknowledgement Response Time",
    "response_times.created_to_completed": "Completion Response Time",
    "sla.breach_rate": "SLA Breaches",
    "recovery.escalations": "Escalations",
    "recovery.reminders": "SLA Reminders",
    "recovery.reassignments": "Task Reassignments",
    "recovery.recovered_without_manager": "Recovered Without Manager",
    "recovery.reopened_pct": "Reopened Requests",
    "recovery.verification.verified_pct": "Guest Verification",
    "agent.tasks_created": "Agent-Created Tasks",
    "agent.approvals_requested": "Approvals Requested",
    "agent.emergencies": "Emergency Alerts",
    "agent.blocked_injections": "Blocked Injections",
  };
  if (KNOWN_LABELS[metric]) {
    return KNOWN_LABELS[metric];
  }
  return metric
    .split(".")
    .map((part) =>
      part
        .split("_")
        .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : ""))
        .join(" "),
    )
    .join(" · ");
}

function fmtHotelTime(iso: unknown, timeZone: string): string {
  if (typeof iso !== "string") {
    return "–";
  }
  return new Date(iso).toLocaleString("en-GB", {
    timeZone,
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function MiniSparkline({ points, color }: { points: number[]; color: string }) {
  const safe = points.length >= 2 ? points : [0, 1, 0, 1];
  const max = Math.max(1, ...safe);
  const min = Math.min(0, ...safe);
  const span = Math.max(1, max - min);
  const coords = safe
    .map((val, idx) => {
      const x = (idx / (safe.length - 1)) * 56;
      const y = 16 - ((val - min) / span) * 12;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <svg aria-hidden="true" viewBox="0 0 56 18" className="h-4 w-14 shrink-0" fill="none">
      <polyline
        points={coords}
        stroke={color}
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function KpiCard({
  label,
  metricObj,
  suffix,
  sparkPoints,
  tone,
  deltaLabel,
  onClick,
}: {
  label: string;
  metricObj: MetricValue;
  suffix: string;
  sparkPoints: number[];
  tone: "gold" | "success" | "warning" | "danger";
  deltaLabel: string;
  onClick: () => void;
}) {
  const [display, setDisplay] = useState<number | null>(metricObj.value);

  useEffect(() => {
    const target = metricObj.value;
    if (target === null || target === undefined) {
      setDisplay(null);
      return;
    }
    const finalValue: number = target;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      setDisplay(finalValue);
      return;
    }
    let frame = 0;
    const start = performance.now();
    const duration = 450;
    function tick(now: number) {
      const p = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - p, 3);
      const next = Number.isInteger(finalValue)
        ? Math.round(finalValue * eased)
        : Number((finalValue * eased).toFixed(1));
      setDisplay(next);
      if (p < 1) {
        frame = window.requestAnimationFrame(tick);
      }
    }
    frame = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(frame);
  }, [metricObj.value]);

  const glowClass =
    tone === "success"
      ? "shadow-[0_8px_24px_-12px_rgba(31,138,91,0.35)] border-success/25"
      : tone === "danger"
        ? "shadow-[0_8px_24px_-12px_rgba(179,38,30,0.38)] border-danger/30"
        : tone === "warning"
          ? "shadow-[0_8px_24px_-12px_rgba(183,121,31,0.35)] border-warning/30"
          : "shadow-[0_8px_24px_-12px_rgba(201,162,75,0.3)] border-line";

  const sparkColor =
    tone === "success"
      ? "#1F8A5B"
      : tone === "danger"
        ? "#B3261E"
        : tone === "warning"
          ? "#B7791F"
          : "#C9A24B";

  const deltaClass =
    tone === "success"
      ? "text-success"
      : tone === "danger"
        ? "text-danger"
        : tone === "warning"
          ? "text-warning"
          : "text-gold-700";

  return (
    <button
      type="button"
      title={metricObj.definition}
      onClick={onClick}
      className={`overflow-hidden rounded-2xl border bg-white p-4 text-left transition duration-200 hover:border-gold-500 ${glowClass}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-xs text-muted">{label}</span>
        <span className="shrink-0">
          <MiniSparkline points={sparkPoints} color={sparkColor} />
        </span>
      </div>
      <div className="mt-1.5 font-mono text-2xl font-semibold tabular-nums text-navy-950">
        {fmtNum(display, suffix)}
      </div>
      <div className="mt-1.5 flex items-center justify-between gap-2 text-[10px] tabular-nums">
        <span className={`font-semibold ${deltaClass}`}>{deltaLabel}</span>
        {metricObj.p90 !== undefined && (
          <span className="text-muted">
            p90: {fmtNum(metricObj.p90, suffix)} · n={metricObj.count ?? 0}
          </span>
        )}
      </div>
    </button>
  );
}

/**
 * Manager Overview tab: KPIs, 24h hotel chart, breakdowns, workload, drilldowns, and live board.
 */
export function OverviewTab({ zone }: { zone: string }) {
  const [range, setRange] = useState<RangeKey>("24h");
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [drilldown, setDrilldown] = useState<DrilldownResponse | null>(null);
  const [loadingDrilldown, setLoadingDrilldown] = useState(false);

  const loadAnalytics = useCallback(async () => {
    try {
      const res = await apiRequest<AnalyticsData>(`/manager/analytics?range=${range}`);
      setData(res);
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, [range]);

  useEffect(() => {
    void loadAnalytics();
    const timer = window.setInterval(() => {
      void loadAnalytics();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [loadAnalytics]);

  async function openDrilldown(metric: string) {
    setLoadingDrilldown(true);
    try {
      const res = await apiRequest<DrilldownResponse>(
        `/manager/analytics/drilldown?metric=${encodeURIComponent(metric)}&range=${range}`,
      );
      setDrilldown(res);
    } finally {
      setLoadingDrilldown(false);
    }
  }

  const maxStaffTasks = Math.max(
    1,
    ...(data?.workload.by_staff.map((s) => s.open_tasks + s.completed_in_range) ?? [1]),
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-3xl font-semibold text-navy-950">
            Operations Overview
          </h2>
          <p className="mt-1 text-sm text-muted">
            Live hotel request volume, SLA response times, and staff workload in {zone} time.
          </p>
        </div>

        <div className="flex gap-1 rounded-xl border border-line bg-sand p-1">
          {(["today", "24h", "7d", "all"] as const).map((r) => (
            <button
              key={r}
              type="button"
              onClick={() => setRange(r)}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold uppercase transition ${
                range === r ? "bg-navy-900 text-ivory" : "text-muted hover:text-ink"
              }`}
            >
              {r}
            </button>
          ))}
        </div>
      </div>

      {data?.includes_simulation && (
        <Toast tone="warning" message="Sandbox data: includes simulated staff" />
      )}

      {!data ? (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-24 w-full" />
          ))}
        </div>
      ) : (
        <>
          <section className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {(
              [
                [
                  "Guest rating",
                  {
                    metric: "feedback.average_rating",
                    value: data.feedback_kpis?.average_rating ?? null,
                    definition: "Average post-checkout guest rating (1–5).",
                  },
                  "/5",
                  "gold",
                  `${data.feedback_kpis?.submitted_count ?? 0} reviews`,
                ],
                [
                  "Covers today",
                  {
                    metric: "dining.covers_today",
                    value: data.covers_today ?? 0,
                    definition: "Confirmed, seated, and completed restaurant covers booked for today.",
                  },
                  "",
                  "gold",
                  "Dining covers",
                ],
                [
                  "Open now",
                  data.requests.open_now,
                  "",
                  (data.requests.open_now.value ?? 0) > 10 ? "warning" : "gold",
                  (data.requests.open_now.value ?? 0) === 0 ? "Clear queue" : "Active queue",
                ],
                [
                  "Median ack",
                  data.response_times.assigned_to_acknowledged,
                  "m",
                  (data.response_times.assigned_to_acknowledged.value ?? 0) <= 5
                    ? "success"
                    : "warning",
                  (data.response_times.assigned_to_acknowledged.value ?? 0) <= 5
                    ? "Within SLA"
                    : "Watch SLA",
                ],
                [
                  "Median complete",
                  data.response_times.created_to_completed,
                  "m",
                  "gold",
                  "End-to-end",
                ],
                [
                  "SLA breach rate",
                  data.sla.breach_rate,
                  "%",
                  (data.sla.breach_rate.value ?? 0) > 10
                    ? "danger"
                    : (data.sla.breach_rate.value ?? 0) > 0
                      ? "warning"
                      : "success",
                  (data.sla.breach_rate.value ?? 0) === 0 ? "Zero breaches" : "Recovering",
                ],
                [
                  "Escalations",
                  data.recovery.escalations,
                  "",
                  (data.recovery.escalations.value ?? 0) > 0 ? "danger" : "success",
                  (data.recovery.escalations.value ?? 0) === 0 ? "None escalated" : "Needs attention",
                ],
                [
                  "Guest-verified %",
                  data.recovery.verification.verified_pct,
                  "%",
                  (data.recovery.verification.verified_pct.value ?? 0) >= 80 ? "success" : "gold",
                  "Guest confirmed",
                ],
              ] as const
            ).map(([label, metricObj, suffix, tone, deltaLabel]) => (
              <KpiCard
                key={metricObj.metric}
                label={label}
                metricObj={metricObj}
                suffix={suffix}
                sparkPoints={data.tasks_per_hour.slice(-8).map((h) => h.count)}
                tone={tone}
                deltaLabel={deltaLabel}
                onClick={() => void openDrilldown(metricObj.metric)}
              />
            ))}
          </section>

          <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <div className="mb-3 flex items-center justify-between">
                <h3 className="text-sm font-semibold text-navy-950">
                  Tasks created per hour (last 24h, {zone} time)
                </h3>
                <span className="text-[11px] text-muted">Click bar to drill down</span>
              </div>
              <div className="h-52 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.tasks_per_hour}>
                    <XAxis dataKey="label" stroke="#5B6178" fontSize={10} interval={2} />
                    <YAxis stroke="#5B6178" fontSize={10} allowDecimals={false} />
                    <RechartsTooltip
                      contentStyle={{
                        backgroundColor: "#0B1530",
                        borderColor: "#C9A24B",
                        color: "#FAF7F0",
                        fontSize: "12px",
                        borderRadius: "12px",
                      }}
                    />
                    <Bar
                      dataKey="count"
                      fill="#C9A24B"
                      radius={[4, 4, 0, 0]}
                      onClick={(barData) => {
                        const key = (barData as { hour_key?: string })?.hour_key;
                        if (key) {
                          void openDrilldown(`hour.${key}`);
                        }
                      }}
                    />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>

            <div className="space-y-4">
              <Card>
                <h3 className="text-sm font-semibold text-navy-950">By department</h3>
                <div className="mt-3 space-y-1.5 text-xs">
                  {Object.entries(data.requests.by_department).length === 0 ? (
                    <p className="text-muted">No tasks in range.</p>
                  ) : (
                    Object.entries(data.requests.by_department).map(([dept, cnt]) => (
                      <button
                        key={dept}
                        type="button"
                        onClick={() => void openDrilldown(`department.${dept}`)}
                        className="flex w-full items-center justify-between rounded-lg px-2 py-1.5 hover:bg-sand/70"
                      >
                        <span className="font-mono text-ink">{dept}</span>
                        <span className="font-mono font-semibold tabular-nums text-navy-950">
                          {cnt}
                        </span>
                      </button>
                    ))
                  )}
                </div>
              </Card>

              <Card>
                <h3 className="text-sm font-semibold text-navy-950">By status</h3>
                <div className="mt-3 space-y-1.5 text-xs">
                  {Object.entries(data.requests.by_status).length === 0 ? (
                    <p className="text-muted">No tasks in range.</p>
                  ) : (
                    Object.entries(data.requests.by_status).map(([st, cnt]) => (
                      <button
                        key={st}
                        type="button"
                        onClick={() => void openDrilldown(`status.${st}`)}
                        className="flex w-full items-center justify-between rounded-lg px-2 py-1.5 hover:bg-sand/70"
                      >
                        <span className="font-mono text-ink">{st}</span>
                        <span className="font-mono font-semibold tabular-nums text-navy-950">
                          {cnt}
                        </span>
                      </button>
                    ))
                  )}
                </div>
              </Card>
            </div>
          </section>

          <section className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
            {(
              [
                ["Total tasks", data.requests.total, ""],
                ["Completed", data.requests.completed, ""],
                ["SLA breaches", data.sla.breaches, ""],
                ["Ack on time", data.sla.ack_on_time_pct, "%"],
                ["Recovered auto", data.recovery.recovered_without_manager, ""],
                ["Agent tasks", data.agent.tasks_created, ""],
                ["Agent latency", data.agent.median_latency_ms, "ms"],
                ["Trans. approved", data.agent.translation_approval_pct, "%"],
              ] as const
            ).map(([label, metricObj, suffix]) => (
              <button
                key={metricObj.metric}
                type="button"
                title={metricObj.definition}
                onClick={() => void openDrilldown(metricObj.metric)}
                className="rounded-xl border border-line bg-white p-3 text-left transition hover:border-gold-500"
              >
                <div className="text-[11px] text-muted">{label}</div>
                <div className="mt-1 font-mono text-base font-semibold tabular-nums text-navy-950">
                  {fmtNum(metricObj.value, suffix)}
                </div>
              </button>
            ))}
          </section>

          <Card>
            <h3 className="mb-3 text-sm font-semibold text-navy-950">Staff workload</h3>
            <Table>
              <thead className="sticky top-0 bg-sand text-muted">
                <tr>
                  <th className="px-3 py-2.5 font-medium">Staff</th>
                  <th className="px-3 py-2.5 font-medium">Department</th>
                  <th className="px-3 py-2.5 font-medium">Shift</th>
                  <th className="px-3 py-2.5 font-medium">Load (open / done)</th>
                  <th className="px-3 py-2.5 font-medium">Median ack</th>
                  <th className="px-3 py-2.5 font-medium">Median complete</th>
                  <th className="px-3 py-2.5 font-medium">Reminders</th>
                  <th className="px-3 py-2.5 font-medium">Guest issues</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {data.workload.by_staff.map((row) => {
                  const totalLoad = row.open_tasks + row.completed_in_range;
                  const barPct = Math.round((totalLoad / maxStaffTasks) * 100);
                  return (
                    <tr
                      key={row.staff_id}
                      onClick={() => void openDrilldown(`staff.${row.staff_id}`)}
                      className="cursor-pointer transition hover:bg-ivory"
                    >
                      <td className="px-3 py-2 font-medium text-navy-950">{row.name}</td>
                      <td className="px-3 py-2 font-mono text-muted">{row.department}</td>
                      <td className="px-3 py-2">
                        {row.on_shift_now ? (
                          <Badge tone="success">on shift</Badge>
                        ) : (
                          <span className="text-[11px] text-muted">off</span>
                        )}
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex items-center gap-2">
                          <div className="h-2 w-28 overflow-hidden rounded-full bg-sand">
                            <div
                              className="h-full bg-navy-800"
                              style={{ width: `${barPct}%` }}
                            />
                          </div>
                          <span className="font-mono tabular-nums text-ink">
                            {row.open_tasks} / {row.completed_in_range}
                          </span>
                        </div>
                      </td>
                      <td className="px-3 py-2 font-mono tabular-nums text-ink">
                        {fmtNum(row.median_ack_min, "m")}
                      </td>
                      <td className="px-3 py-2 font-mono tabular-nums text-ink">
                        {fmtNum(row.median_complete_min, "m")}
                      </td>
                      <td className="px-3 py-2 font-mono tabular-nums text-ink">
                        {row.reminders_needed ?? 0}
                      </td>
                      <td className="px-3 py-2 font-mono tabular-nums text-ink">
                        {(row.guest_reported_issues ?? 0) > 0 ? (
                          <Badge tone="danger">{row.guest_reported_issues}</Badge>
                        ) : (
                          0
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          </Card>
        </>
      )}

      <TaskBoardTab embedded />

      <Modal
        open={Boolean(drilldown || loadingDrilldown)}
        onClose={() => setDrilldown(null)}
        title={drilldown ? formatDrilldownTitle(drilldown.metric, data) : "Loading details..."}
        subtitle={drilldown?.definition}
      >
        <div className="max-h-[60vh] overflow-y-auto">
          {loadingDrilldown ? (
            <div className="space-y-2">
              <Skeleton className="h-12 w-full bg-navy-800" />
              <Skeleton className="h-12 w-full bg-navy-800" />
            </div>
          ) : !drilldown || drilldown.items.length === 0 ? (
            <EmptyState title="No matching records" />
          ) : (
            <ul className="space-y-2 text-xs">
              {drilldown.items.map((item, idx) => (
                <li
                  key={String(item.id ?? idx)}
                  className="rounded-xl border border-gold-500/20 bg-navy-950/70 p-3 text-ivory"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium">
                      {String(item.title || item.summary || item.action || item.rule || item.id)}
                    </span>
                    <span className="font-mono tabular-nums text-slate-400">
                      {fmtHotelTime(item.created_at || item.timestamp, zone)}
                    </span>
                  </div>
                  <div className="mt-1 text-slate-400">
                    {item.status ? `Status: ${String(item.status)} · ` : ""}
                    {item.department ? `Dept: ${String(item.department)} · ` : ""}
                    {item.room ? `Room: ${String(item.room)}` : ""}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </Modal>
    </div>
  );
}
