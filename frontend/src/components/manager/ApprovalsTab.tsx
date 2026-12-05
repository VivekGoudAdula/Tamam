import { useCallback, useEffect, useState } from "react";
import { ApiError, apiRequest } from "../../lib/api";

export interface ApprovalItem {
  id: string;
  guest_id: string;
  guest_name: string;
  room: string;
  tier: string;
  action_type: string;
  summary: string;
  triggering_rule: string;
  details: Record<string, unknown> | null;
  proposed_by: string;
  status: "pending" | "approved" | "rejected";
  decision_note: string | null;
  decided_by: string | null;
  decided_at: string | null;
  task_id: string | null;
  created_at: string;
}

interface ApprovalsListResponse {
  pending_count: number;
  items: ApprovalItem[];
}

interface ApprovalsTabProps {
  onPendingCountChange?: (count: number) => void;
}

/**
 * Manager Approvals tab with pending cards, approve/reject controls, history, and 5s polling.
 */
export function ApprovalsTab({ onPendingCountChange }: ApprovalsTabProps) {
  const [items, setItems] = useState<ApprovalItem[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [rejectingId, setRejectingId] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadApprovals = useCallback(async () => {
    try {
      const data = await apiRequest<ApprovalsListResponse>("/manager/approvals");
      setItems(data.items);
      onPendingCountChange?.(data.pending_count);
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, [onPendingCountChange]);

  useEffect(() => {
    void loadApprovals();
    const timer = window.setInterval(() => {
      void loadApprovals();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [loadApprovals]);

  async function handleApprove(approvalId: string) {
    setBusyId(approvalId);
    setError(null);
    try {
      const note = notes[approvalId]?.trim() || undefined;
      await apiRequest(`/manager/approvals/${approvalId}/approve`, {
        method: "POST",
        body: JSON.stringify({ note }),
      });
      await loadApprovals();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to approve request");
    } finally {
      setBusyId(null);
    }
  }

  async function handleConfirmReject(approvalId: string) {
    const reason = rejectReason.trim();
    if (!reason) {
      setError("Rejection reason is required.");
      return;
    }
    setBusyId(approvalId);
    setError(null);
    try {
      await apiRequest(`/manager/approvals/${approvalId}/reject`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      });
      setRejectingId(null);
      setRejectReason("");
      await loadApprovals();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to reject request");
    } finally {
      setBusyId(null);
    }
  }

  const pending = items.filter((item) => item.status === "pending");
  const history = items.filter((item) => item.status !== "pending");

  return (
    <div className="space-y-6">
      {error && (
        <p className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {error}
        </p>
      )}

      <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <h2 className="text-base font-semibold text-white">
          Pending approvals ({pending.length})
        </h2>

        {pending.length === 0 ? (
          <p className="mt-4 text-sm text-slate-400">No pending approval requests.</p>
        ) : (
          <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
            {pending.map((item) => (
              <div
                key={item.id}
                className="space-y-3 rounded-lg border border-slate-800 bg-slate-950/70 p-4 text-xs"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-sm font-semibold text-white">
                      {item.guest_name} · Room {item.room}
                    </div>
                    <div className="mt-0.5 text-slate-400">
                      Tier: <span className="uppercase text-slate-200">{item.tier}</span> ·{" "}
                      <span className="font-mono text-amber-300">{item.action_type}</span>
                    </div>
                  </div>
                  <span className="rounded-full bg-amber-500/20 px-2.5 py-0.5 text-[10px] font-semibold uppercase text-amber-300">
                    pending
                  </span>
                </div>

                <div className="rounded border border-slate-800 bg-slate-900/70 p-2.5 text-slate-200">
                  <div>
                    <span className="text-slate-400">Request: </span>
                    {item.summary}
                  </div>
                  <div className="mt-1 text-[11px] text-rose-300">
                    Rule: {item.triggering_rule}
                  </div>
                </div>

                {rejectingId === item.id ? (
                  <div className="space-y-2 pt-1">
                    <input
                      type="text"
                      value={rejectReason}
                      onChange={(e) => setRejectReason(e.target.value)}
                      placeholder="Required rejection reason..."
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white placeholder-slate-500 focus:border-rose-500 focus:outline-none"
                    />
                    <div className="flex gap-2">
                      <button
                        type="button"
                        disabled={busyId === item.id}
                        onClick={() => void handleConfirmReject(item.id)}
                        className="rounded-lg bg-rose-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-600 disabled:opacity-50"
                      >
                        Confirm reject
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setRejectingId(null);
                          setRejectReason("");
                        }}
                        className="rounded-lg bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-2 pt-1">
                    <input
                      type="text"
                      value={notes[item.id] ?? ""}
                      onChange={(e) =>
                        setNotes((prev) => ({ ...prev, [item.id]: e.target.value }))
                      }
                      placeholder="Optional approval note"
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                    />
                    <div className="flex gap-2">
                      <button
                        type="button"
                        disabled={busyId === item.id}
                        onClick={() => void handleApprove(item.id)}
                        className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        disabled={busyId === item.id}
                        onClick={() => {
                          setRejectingId(item.id);
                          setRejectReason("");
                        }}
                        className="rounded-lg bg-rose-900/80 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-800 disabled:opacity-50"
                      >
                        Reject
                      </button>
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <h2 className="text-base font-semibold text-white">Decision history</h2>
        {history.length === 0 ? (
          <p className="mt-4 text-sm text-slate-400">No past decisions yet.</p>
        ) : (
          <ul className="mt-4 space-y-2 text-xs">
            {history.map((item) => (
              <li
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/60 px-4 py-3"
              >
                <div>
                  <span className="font-medium text-white">
                    {item.guest_name} (Room {item.room})
                  </span>{" "}
                  <span className="text-slate-400">— {item.summary}</span>
                  {item.decision_note && (
                    <span className="ml-2 text-slate-400">({item.decision_note})</span>
                  )}
                </div>
                <div className="flex items-center gap-3">
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold uppercase ${
                      item.status === "approved"
                        ? "bg-emerald-500/20 text-emerald-300"
                        : "bg-rose-500/20 text-rose-300"
                    }`}
                  >
                    {item.status}
                  </span>
                  <span className="font-mono text-slate-400">
                    {item.decided_at ? new Date(item.decided_at).toLocaleString() : ""}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
