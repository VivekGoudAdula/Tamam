import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "../../lib/api";
import type { AuditEventItem } from "../../types/tasks";

interface AuditListResponse {
  total: number;
  skip: number;
  limit: number;
  items: AuditEventItem[];
}

const ACTIONS = [
  "",
  "task.created",
  "task.assigned",
  "task.acknowledged",
  "task.completed",
  "task.cancelled",
  "task.reopened",
];

const PAGE_SIZE = 20;

/**
 * Manager Audit Log tab with action/task filters, paging, and per-task timeline drilldown.
 */
export function AuditLogTab() {
  const [taskIdFilter, setTaskIdFilter] = useState("");
  const [actionFilter, setActionFilter] = useState("");
  const [skip, setSkip] = useState(0);
  const [data, setData] = useState<AuditListResponse | null>(null);
  const [loading, setLoading] = useState(false);

  const loadAudit = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({
        skip: String(skip),
        limit: String(PAGE_SIZE),
      });
      if (taskIdFilter.trim()) {
        params.set("task_id", taskIdFilter.trim());
      }
      if (actionFilter) {
        params.set("action", actionFilter);
      }
      const res = await apiRequest<AuditListResponse>(`/manager/audit?${params.toString()}`);
      setData(res);
    } finally {
      setLoading(false);
    }
  }, [skip, taskIdFilter, actionFilter]);

  useEffect(() => {
    void loadAudit();
  }, [loadAudit]);

  const total = data?.total ?? 0;
  const startRow = total === 0 ? 0 : skip + 1;
  const endRow = Math.min(skip + PAGE_SIZE, total);

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold text-white">
          {taskIdFilter.trim() ? `Task timeline (${taskIdFilter.trim()})` : "Audit log"}
        </h2>

        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={taskIdFilter}
            onChange={(e) => {
              setTaskIdFilter(e.target.value);
              setSkip(0);
            }}
            placeholder="Filter by task ID"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
          />
          <select
            value={actionFilter}
            onChange={(e) => {
              setActionFilter(e.target.value);
              setSkip(0);
            }}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white focus:border-emerald-500 focus:outline-none"
          >
            {ACTIONS.map((act) => (
              <option key={act || "all"} value={act}>
                {act || "All actions"}
              </option>
            ))}
          </select>
          {taskIdFilter && (
            <button
              type="button"
              onClick={() => {
                setTaskIdFilter("");
                setSkip(0);
              }}
              className="rounded-lg bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
            >
              Clear task filter
            </button>
          )}
        </div>
      </div>

      <div className="mt-4 overflow-x-auto">
        {loading ? (
          <p className="py-8 text-center text-sm text-slate-400">Loading audit events...</p>
        ) : !data || data.items.length === 0 ? (
          <p className="py-8 text-center text-sm text-slate-400">No audit events recorded yet.</p>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-slate-400">
                <th className="px-3 py-2 font-medium">Timestamp</th>
                <th className="px-3 py-2 font-medium">Task ID</th>
                <th className="px-3 py-2 font-medium">Action</th>
                <th className="px-3 py-2 font-medium">Transition</th>
                <th className="px-3 py-2 font-medium">Actor</th>
                <th className="px-3 py-2 font-medium">Note</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {data.items.map((ev) => (
                <tr key={ev.id} className="hover:bg-slate-950/40">
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-slate-300">
                    {new Date(ev.timestamp).toLocaleString()}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 font-mono">
                    <button
                      type="button"
                      onClick={() => {
                        setTaskIdFilter(ev.task_id);
                        setSkip(0);
                      }}
                      className="text-emerald-400 hover:underline"
                    >
                      {ev.task_id}
                    </button>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-slate-200">
                    {ev.action}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-slate-300">
                    {ev.status_before ?? "—"} → {ev.status_after}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-slate-300">
                    {ev.actor.role} ({ev.actor.type})
                  </td>
                  <td className="max-w-xs truncate px-3 py-2 text-slate-400">
                    {ev.note ?? "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="mt-4 flex items-center justify-between text-xs text-slate-400">
        <span>
          Showing {startRow}–{endRow} of {total}
        </span>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setSkip(Math.max(0, skip - PAGE_SIZE))}
            disabled={skip === 0 || loading}
            className="rounded-md border border-slate-700 px-3 py-1.5 text-slate-200 hover:bg-slate-800 disabled:opacity-40"
          >
            Previous
          </button>
          <button
            type="button"
            onClick={() => setSkip(skip + PAGE_SIZE)}
            disabled={skip + PAGE_SIZE >= total || loading}
            className="rounded-md border border-slate-700 px-3 py-1.5 text-slate-200 hover:bg-slate-800 disabled:opacity-40"
          >
            Next
          </button>
        </div>
      </div>
    </section>
  );
}
