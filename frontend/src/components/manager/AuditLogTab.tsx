import { useAuth } from "../../context/AuthContext";
import { Download } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, EmptyState, Input, Select, Skeleton, Table } from "../ui";
import { apiRequest, getStoredToken } from "../../lib/api";
import type { AuditEventItem } from "../../types/tasks";

interface AuditListResponse {
  total: number;
  skip: number;
  limit: number;
  items: AuditEventItem[];
}

const API_URL = (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/+$/, "");

const ACTIONS = [
  "",
  "task.created",
  "task.assigned",
  "task.reminded",
  "task.reassigned",
  "task.acknowledged",
  "task.completed",
  "task.cancelled",
  "task.reopened",
  "task.escalated",
  "task.confirmation_requested",
  "task.confirmed",
  "task.unconfirmed",
  "approval.requested",
  "approval.approved",
  "approval.rejected",
  "policy.blocked",
  "emergency.escalated",
  "alert.acknowledged",
  "pii.revealed",
  "audit.exported",
];

const ACTOR_TYPES = ["", "user", "agent", "system", "simulated_staff"];
const PAGE_SIZE = 20;

function actorBadgeTone(actorType: string): "success" | "navy" | "warning" | "neutral" {
  switch (actorType) {
    case "user":
      return "success";
    case "agent":
      return "navy";
    case "simulated_staff":
      return "warning";
    default:
      return "neutral";
  }
}

function formatDurationDelta(prevIso: string | null, currIso: string): string {
  if (!prevIso) {
    return "start";
  }
  const diffSec = Math.max(
    0,
    Math.round((new Date(currIso).getTime() - new Date(prevIso).getTime()) / 1000),
  );
  if (diffSec < 60) {
    return `+${diffSec}s`;
  }
  const mins = Math.floor(diffSec / 60);
  const secs = diffSec % 60;
  return secs > 0 ? `+${mins}m ${secs}s` : `+${mins}m`;
}

function formatHotel(zone: string, iso: string): string {
  return new Date(iso).toLocaleString("en-GB", { timeZone: zone });
}

/**
 * Manager Audit Log tab with filters, chronological per-task timeline, and CSV export.
 */
export function AuditLogTab() {
  const zone = useAuth().user?.hotel_timezone || "UTC";
  const [taskIdFilter, setTaskIdFilter] = useState("");
  const [actorTypeFilter, setActorTypeFilter] = useState("");
  const [actionFilter, setActionFilter] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [skip, setSkip] = useState(0);
  const [data, setData] = useState<AuditListResponse | null>(null);
  const [loading, setLoading] = useState(false);

  const isTimeline = Boolean(taskIdFilter.trim());

  const buildFilterParams = useCallback(
    (includePaging: boolean) => {
      const params = new URLSearchParams();
      if (includePaging) {
        params.set("skip", String(skip));
        params.set("limit", String(isTimeline ? 200 : PAGE_SIZE));
        params.set("order", isTimeline ? "asc" : "desc");
      }
      if (taskIdFilter.trim()) {
        params.set("task_id", taskIdFilter.trim());
      }
      if (actorTypeFilter) {
        params.set("actor_type", actorTypeFilter);
      }
      if (actionFilter) {
        params.set("action", actionFilter);
      }
      if (startDate) {
        params.set("start_date", startDate);
      }
      if (endDate) {
        params.set("end_date", endDate);
      }
      return params;
    },
    [skip, isTimeline, taskIdFilter, actorTypeFilter, actionFilter, startDate, endDate],
  );

  const loadAudit = useCallback(async () => {
    setLoading(true);
    try {
      const params = buildFilterParams(true);
      const res = await apiRequest<AuditListResponse>(`/manager/audit?${params.toString()}`);
      setData(res);
    } finally {
      setLoading(false);
    }
  }, [buildFilterParams]);

  useEffect(() => {
    void loadAudit();
  }, [loadAudit]);

  async function handleExportCsv() {
    const params = buildFilterParams(false);
    const token = getStoredToken();
    const res = await fetch(`${API_URL}/manager/audit/export?${params.toString()}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      return;
    }
    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "tamam-audit.csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(url);
    await loadAudit();
  }

  const total = data?.total ?? 0;
  const startRow = total === 0 ? 0 : skip + 1;
  const endRow = Math.min(skip + PAGE_SIZE, total);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-3xl font-semibold text-navy-950">
            {isTimeline ? `Task Timeline (${taskIdFilter.trim()})` : "Audit Trail"}
          </h2>
          <p className="mt-1 text-sm text-muted">
            Append-only operational ledger in {zone} time with masked PII.
          </p>
        </div>

        <Button
          variant="secondary"
          size="sm"
          onClick={() => void handleExportCsv()}
          className="border-line text-ink"
        >
          <Download className="h-3.5 w-3.5" />
          <span>Export CSV</span>
        </Button>
      </div>

      <Card>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Input
            type="text"
            value={taskIdFilter}
            onChange={(e) => {
              setTaskIdFilter(e.target.value);
              setSkip(0);
            }}
            placeholder="Task ID (opens timeline)"
          />
          <Select
            value={actorTypeFilter}
            onChange={(e) => {
              setActorTypeFilter(e.target.value);
              setSkip(0);
            }}
          >
            {ACTOR_TYPES.map((t) => (
              <option key={t || "all"} value={t}>
                {t || "All actor types"}
              </option>
            ))}
          </Select>
          <Select
            value={actionFilter}
            onChange={(e) => {
              setActionFilter(e.target.value);
              setSkip(0);
            }}
          >
            {ACTIONS.map((act) => (
              <option key={act || "all"} value={act}>
                {act || "All actions"}
              </option>
            ))}
          </Select>
          <Input
            type="date"
            value={startDate}
            onChange={(e) => {
              setStartDate(e.target.value);
              setSkip(0);
            }}
          />
          <Input
            type="date"
            value={endDate}
            onChange={(e) => {
              setEndDate(e.target.value);
              setSkip(0);
            }}
          />
        </div>

        {isTimeline && (
          <div className="mt-3">
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setTaskIdFilter("");
                setSkip(0);
              }}
              className="border-line text-ink"
            >
              Clear task filter
            </Button>
          </div>
        )}

        <div className="mt-5">
          {loading ? (
            <div className="space-y-2">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          ) : !data || data.items.length === 0 ? (
            <EmptyState title="No audit events recorded yet" />
          ) : isTimeline ? (
            <ol className="space-y-3 border-l-2 border-gold-500/40 pl-4">
              {data.items.map((ev, idx) => {
                const prevTs = idx > 0 ? data.items[idx - 1].timestamp : null;
                const delta = formatDurationDelta(prevTs, ev.timestamp);
                const isSim = ev.actor.type === "simulated_staff";
                return (
                  <li
                    key={ev.id}
                    className="rounded-xl border border-line bg-ivory/60 p-3 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone={actorBadgeTone(ev.actor.type)}>
                          {ev.actor.role} ({ev.actor.type})
                        </Badge>
                        {isSim && <Badge tone="warning">simulated</Badge>}
                        <span className="font-mono font-semibold text-navy-950">{ev.action}</span>
                        <span className="font-mono text-muted">
                          {ev.status_before ?? "—"} → {ev.status_after}
                        </span>
                      </div>
                      <div className="flex items-center gap-3 font-mono tabular-nums text-muted">
                        <span className="font-semibold text-success">{delta}</span>
                        <span>{formatHotel(zone, ev.timestamp)}</span>
                      </div>
                    </div>
                    {ev.note && <p className="mt-1.5 text-ink">{ev.note}</p>}
                  </li>
                );
              })}
            </ol>
          ) : (
            <>
              <Table>
                <thead className="sticky top-0 bg-sand text-muted">
                  <tr>
                    <th className="px-3 py-2.5 font-medium">Timestamp</th>
                    <th className="px-3 py-2.5 font-medium">Task ID</th>
                    <th className="px-3 py-2.5 font-medium">Action</th>
                    <th className="px-3 py-2.5 font-medium">Transition</th>
                    <th className="px-3 py-2.5 font-medium">Actor</th>
                    <th className="px-3 py-2.5 font-medium">Note</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {data.items.map((ev) => (
                    <tr key={ev.id} className="transition hover:bg-ivory">
                      <td className="whitespace-nowrap px-3 py-2 font-mono tabular-nums text-muted">
                        {formatHotel(zone, ev.timestamp)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 font-mono">
                        <button
                          type="button"
                          onClick={() => {
                            setTaskIdFilter(ev.task_id);
                            setSkip(0);
                          }}
                          className="text-royal hover:underline"
                        >
                          {ev.task_id}
                        </button>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 font-mono text-navy-950">
                        {ev.action}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 font-mono text-muted">
                        {ev.status_before ?? "—"} → {ev.status_after}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2">
                        <div className="flex items-center gap-1.5">
                          <Badge tone={actorBadgeTone(ev.actor.type)}>
                            {ev.actor.role} ({ev.actor.type})
                          </Badge>
                          {ev.actor.type === "simulated_staff" && (
                            <Badge tone="warning">simulated</Badge>
                          )}
                        </div>
                      </td>
                      <td className="max-w-xs truncate px-3 py-2 text-muted">
                        {ev.note ?? "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </Table>

              <div className="mt-4 flex items-center justify-between text-xs text-muted">
                <span className="tabular-nums">
                  Showing {startRow}–{endRow} of {total}
                </span>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => setSkip(Math.max(0, skip - PAGE_SIZE))}
                    disabled={skip === 0 || loading}
                    className="border-line text-ink"
                  >
                    Previous
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => setSkip(skip + PAGE_SIZE)}
                    disabled={skip + PAGE_SIZE >= total || loading}
                    className="border-line text-ink"
                  >
                    Next
                  </Button>
                </div>
              </div>
            </>
          )}
        </div>
      </Card>
    </div>
  );
}
