import { useCallback, useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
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
      on_shift_now: boolean;
    }[];
    by_department: {
      department: string;
      open_tasks: number;
      completed_in_range: number;
      median_ack_min: number | null;
      on_shift_now: number;
    }[];
  };
  tasks_per_hour: { hour_key: string; label: string; count: number }[];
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

function fmtDubaiTime(iso: unknown): string {
  if (typeof iso !== "string") {
    return "–";
  }
  return new Date(iso).toLocaleString("en-GB", {
    timeZone: "Asia/Dubai",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/**
 * Manager Overview tab: KPIs, 24h chart, breakdowns, workload, drilldowns, and live board.
 */
export function OverviewTab() {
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
      {data?.includes_simulation && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-950/50 px-4 py-2.5 text-xs font-medium text-amber-200">
          Sandbox data: includes simulated staff
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold text-white">Live Operations Overview (Asia/Dubai)</h2>
        <div className="flex gap-1 rounded-lg border border-slate-800 bg-slate-900 p-1">
          {(["today", "24h", "7d", "all"] as const).map((r) => (
            <button
              key={r}
              type="button"
              onClick={() => setRange(r)}
              className={`rounded-md px-3 py-1 text-xs font-medium uppercase transition ${
                range === r ? "bg-emerald-600 text-white" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {r}
            </button>
          ))}
        </div>
      </div>

      {data && (
        <>
          <section className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {(
              [
                ["Open now", data.requests.open_now, ""],
                ["Median ack", data.response_times.assigned_to_acknowledged, "m"],
                ["Median complete", data.response_times.created_to_completed, "m"],
                ["SLA breach rate", data.sla.breach_rate, "%"],
                ["Escalations", data.recovery.escalations, ""],
                ["Guest-verified %", data.recovery.verification.verified_pct, "%"],
              ] as const
            ).map(([label, metricObj, suffix]) => (
              <button
                key={metricObj.metric}
                type="button"
                title={metricObj.definition}
                onClick={() => void openDrilldown(metricObj.metric)}
                className="rounded-xl border border-slate-800 bg-slate-900 p-4 text-left transition hover:border-emerald-500/60"
              >
                <div className="text-xs text-slate-400">{label}</div>
                <div className="mt-1 font-mono text-2xl font-semibold text-white">
                  {fmtNum(metricObj.value, suffix)}
                </div>
                {metricObj.p90 !== undefined && (
                  <div className="mt-1 text-[10px] text-slate-500">
                    p90: {fmtNum(metricObj.p90, suffix)} · n={metricObj.count ?? 0}
                  </div>
                )}
              </button>
            ))}
          </section>

          <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <div className="rounded-xl border border-slate-800 bg-slate-900 p-4 lg:col-span-2">
              <div className="mb-3 flex items-center justify-between">
                <h3 className="text-sm font-semibold text-white">
                  Tasks created per hour (last 24h, Dubai time)
                </h3>
                <span className="text-[11px] text-slate-400">Click bar to drill down</span>
              </div>
              <div className="h-52 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.tasks_per_hour}>
                    <XAxis dataKey="label" stroke="#94a3b8" fontSize={10} interval={2} />
                    <YAxis stroke="#94a3b8" fontSize={10} allowDecimals={false} />
                    <RechartsTooltip
                      contentStyle={{
                        backgroundColor: "#0f172a",
                        borderColor: "#334155",
                        fontSize: "12px",
                      }}
                    />
                    <Bar
                      dataKey="count"
                      fill="#10b981"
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
            </div>

            <div className="space-y-4">
              <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
                <h3 className="text-sm font-semibold text-white">By department</h3>
                <div className="mt-3 space-y-2 text-xs">
                  {Object.entries(data.requests.by_department).length === 0 ? (
                    <p className="text-slate-500">No tasks in range.</p>
                  ) : (
                    Object.entries(data.requests.by_department).map(([dept, cnt]) => (
                      <button
                        key={dept}
                        type="button"
                        onClick={() => void openDrilldown(`department.${dept}`)}
                        className="flex w-full items-center justify-between rounded px-2 py-1 hover:bg-slate-800"
                      >
                        <span className="font-mono text-slate-300">{dept}</span>
                        <span className="font-mono font-semibold text-white">{cnt}</span>
                      </button>
                    ))
                  )}
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
                <h3 className="text-sm font-semibold text-white">By status</h3>
                <div className="mt-3 space-y-2 text-xs">
                  {Object.entries(data.requests.by_status).length === 0 ? (
                    <p className="text-slate-500">No tasks in range.</p>
                  ) : (
                    Object.entries(data.requests.by_status).map(([st, cnt]) => (
                      <button
                        key={st}
                        type="button"
                        onClick={() => void openDrilldown(`status.${st}`)}
                        className="flex w-full items-center justify-between rounded px-2 py-1 hover:bg-slate-800"
                      >
                        <span className="font-mono text-slate-300">{st}</span>
                        <span className="font-mono font-semibold text-white">{cnt}</span>
                      </button>
                    ))
                  )}
                </div>
              </div>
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
                className="rounded-lg border border-slate-800 bg-slate-900 p-3 text-left transition hover:border-slate-700"
              >
                <div className="text-[11px] text-slate-400">{label}</div>
                <div className="mt-1 font-mono text-base font-semibold text-white">
                  {fmtNum(metricObj.value, suffix)}
                </div>
              </button>
            ))}
          </section>

          <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
            <h3 className="text-sm font-semibold text-white">Staff workload</h3>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800 text-slate-400">
                    <th className="px-3 py-2 font-medium">Staff</th>
                    <th className="px-3 py-2 font-medium">Department</th>
                    <th className="px-3 py-2 font-medium">Shift</th>
                    <th className="px-3 py-2 font-medium">Load (open / done)</th>
                    <th className="px-3 py-2 font-medium">Median ack</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {data.workload.by_staff.map((row) => {
                    const totalLoad = row.open_tasks + row.completed_in_range;
                    const barPct = Math.round((totalLoad / maxStaffTasks) * 100);
                    return (
                      <tr
                        key={row.staff_id}
                        onClick={() => void openDrilldown(`staff.${row.staff_id}`)}
                        className="cursor-pointer hover:bg-slate-950/60"
                      >
                        <td className="px-3 py-2 font-medium text-slate-100">{row.name}</td>
                        <td className="px-3 py-2 font-mono text-slate-300">{row.department}</td>
                        <td className="px-3 py-2">
                          {row.on_shift_now ? (
                            <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] text-emerald-300">
                              on shift
                            </span>
                          ) : (
                            <span className="text-[10px] text-slate-500">off</span>
                          )}
                        </td>
                        <td className="px-3 py-2">
                          <div className="flex items-center gap-2">
                            <div className="h-2 w-28 overflow-hidden rounded bg-slate-800">
                              <div
                                className="h-full bg-emerald-500"
                                style={{ width: `${barPct}%` }}
                              />
                            </div>
                            <span className="font-mono text-slate-300">
                              {row.open_tasks} / {row.completed_in_range}
                            </span>
                          </div>
                        </td>
                        <td className="px-3 py-2 font-mono text-slate-300">
                          {fmtNum(row.median_ack_min, "m")}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      <TaskBoardTab />

      {(drilldown || loadingDrilldown) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
          <div className="max-h-[80vh] w-full max-w-3xl overflow-y-auto rounded-xl border border-slate-800 bg-slate-900 p-5 shadow-xl">
            <div className="flex items-start justify-between gap-4">
              <div>
                <h3 className="text-base font-semibold text-white">
                  Drilldown: {drilldown?.metric ?? "Loading..."}
                </h3>
                {drilldown?.definition && (
                  <p className="mt-0.5 text-xs text-slate-400">{drilldown.definition}</p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setDrilldown(null)}
                className="rounded-lg bg-slate-800 px-3 py-1 text-xs text-slate-200 hover:bg-slate-700"
              >
                Close
              </button>
            </div>

            {loadingDrilldown ? (
              <p className="py-8 text-center text-sm text-slate-400">Loading records...</p>
            ) : !drilldown || drilldown.items.length === 0 ? (
              <p className="py-8 text-center text-sm text-slate-400">No matching records.</p>
            ) : (
              <ul className="mt-4 space-y-2 text-xs">
                {drilldown.items.map((item, idx) => (
                  <li
                    key={String(item.id ?? idx)}
                    className="rounded-lg border border-slate-800 bg-slate-950/70 p-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-medium text-white">
                        {String(item.title || item.summary || item.action || item.rule || item.id)}
                      </span>
                      <span className="font-mono text-slate-400">
                        {fmtDubaiTime(item.created_at || item.timestamp)}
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
        </div>
      )}
    </div>
  );
}
