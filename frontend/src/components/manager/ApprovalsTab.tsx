import { useAuth } from "../../context/AuthContext";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, EmptyState, Input, Toast } from "../ui";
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
  const zone = useAuth().user?.hotel_timezone || "UTC";
  const [items, setItems] = useState<ApprovalItem[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [rejectingId, setRejectingId] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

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
    setToast(null);
    try {
      const note = notes[approvalId]?.trim() || undefined;
      await apiRequest(`/manager/approvals/${approvalId}/approve`, {
        method: "POST",
        body: JSON.stringify({ note }),
      });
      setToast("Request approved and front desk task created.");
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
    setToast(null);
    try {
      await apiRequest(`/manager/approvals/${approvalId}/reject`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      });
      setRejectingId(null);
      setRejectReason("");
      setToast("Request rejected and guest notified.");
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
      <div>
        <h2 className="font-display text-3xl font-semibold text-navy-950">Approvals</h2>
        <p className="mt-1 text-sm text-muted">
          Policy-gated guest requests requiring manager sign-off before execution.
        </p>
      </div>

      {error && <Toast tone="danger" message={error} />}
      {toast && <Toast tone="success" message={toast} />}

      <Card>
        <h3 className="text-base font-semibold text-navy-950">
          Pending approvals ({pending.length})
        </h3>

        {pending.length === 0 ? (
          <div className="mt-4">
            <EmptyState
              title="No pending approval requests"
              description="Restricted requests from guests will appear here."
            />
          </div>
        ) : (
          <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
            {pending.map((item) => (
              <div
                key={item.id}
                className="space-y-3 rounded-xl border border-line bg-ivory/70 p-4 text-xs"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-sm font-semibold text-navy-950">
                      {item.guest_name} · Room {item.room}
                    </div>
                    <div className="mt-0.5 text-muted">
                      Tier: <span className="uppercase text-ink">{item.tier}</span> ·{" "}
                      <span className="font-mono text-gold-700">{item.action_type}</span>
                    </div>
                  </div>
                  <Badge tone="warning">pending</Badge>
                </div>

                <div className="rounded-xl border border-line bg-white p-3 text-ink">
                  <div>
                    <span className="text-muted">Request: </span>
                    {item.summary}
                  </div>
                  <div className="mt-1 text-[11px] text-danger">
                    Rule: {item.triggering_rule}
                  </div>
                  {item.details && (item.details.kind === "extension" || item.details.kind === "early_departure_refund") && (
                    <div className="mt-2 rounded-lg border border-gold-500/30 bg-sand/40 p-2 text-xs text-ink">
                      {typeof item.details.stay_summary === "string" && (
                        <div>{item.details.stay_summary}</div>
                      )}
                      {Boolean(item.details.price_snapshot) && typeof item.details.price_snapshot === "object" && (
                        <div className="mt-1 font-semibold">
                          Extension total: {(item.details.price_snapshot as { currency?: string; total?: number }).currency}{" "}
                          {(item.details.price_snapshot as { currency?: string; total?: number }).total}
                        </div>
                      )}
                      {item.details.kind === "early_departure_refund" && (
                        <div className="mt-1 font-semibold">
                          Requested refund: {String(item.details.currency || "")} {String(item.details.refund_amount || 0)}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {rejectingId === item.id ? (
                  <div className="space-y-2 pt-1">
                    <Input
                      type="text"
                      value={rejectReason}
                      onChange={(e) => setRejectReason(e.target.value)}
                      placeholder="Required rejection reason..."
                    />
                    <div className="flex gap-2">
                      <Button
                        size="sm"
                        disabled={busyId === item.id}
                        onClick={() => void handleConfirmReject(item.id)}
                        className="bg-danger border-danger text-white hover:bg-danger/90"
                      >
                        Confirm reject
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          setRejectingId(null);
                          setRejectReason("");
                        }}
                        className="border-line text-ink"
                      >
                        Cancel
                      </Button>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-2 pt-1">
                    <Input
                      type="text"
                      value={notes[item.id] ?? ""}
                      onChange={(e) =>
                        setNotes((prev) => ({ ...prev, [item.id]: e.target.value }))
                      }
                      placeholder="Optional approval note"
                    />
                    <div className="flex gap-2">
                      <Button
                        size="sm"
                        disabled={busyId === item.id}
                        onClick={() => void handleApprove(item.id)}
                      >
                        Approve
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={busyId === item.id}
                        onClick={() => {
                          setRejectingId(item.id);
                          setRejectReason("");
                        }}
                        className="border-danger/40 text-danger hover:bg-danger/10"
                      >
                        Reject
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card>
        <h3 className="text-base font-semibold text-navy-950">Decision history</h3>
        {history.length === 0 ? (
          <div className="mt-4">
            <EmptyState title="No past decisions yet" />
          </div>
        ) : (
          <ul className="mt-4 space-y-2 text-xs">
            {history.map((item) => (
              <li
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-ivory/60 px-4 py-3"
              >
                <div>
                  <span className="font-semibold text-navy-950">
                    {item.guest_name} (Room {item.room})
                  </span>{" "}
                  <span className="text-muted">— {item.summary}</span>
                  {item.decision_note && (
                    <span className="ml-2 text-muted">({item.decision_note})</span>
                  )}
                </div>
                <div className="flex items-center gap-3">
                  <Badge tone={item.status === "approved" ? "success" : "danger"}>
                    {item.status}
                  </Badge>
                  <span className="font-mono tabular-nums text-muted">
                    {item.decided_at
                      ? new Date(item.decided_at).toLocaleString("en-GB", {
                          timeZone: zone,
                        })
                      : ""}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
