import { RefreshCw, RotateCcw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Input, Modal, Skeleton, Toast } from "../ui";
import { ApiError, apiRequest } from "../../lib/api";

interface PaymentRow {
  id: string;
  booking_id: string;
  booking_code: string;
  provider: string;
  link_id: string;
  provider_ref: string;
  amount: number;
  currency: string;
  display_amount: number;
  display_currency: string;
  converted_to_inr: boolean;
  refunded_amount: number;
  status: "created" | "pending" | "paid" | "failed" | "expired" | "refund_pending" | "refunded";
  created_at: string | null;
}

const STATUS_TONE: Record<PaymentRow["status"], "warning" | "success" | "danger" | "neutral"> = {
  created: "neutral",
  pending: "warning",
  paid: "success",
  failed: "danger",
  expired: "neutral",
  refund_pending: "warning",
  refunded: "neutral",
};

/**
 * Manager Payments tab: tenant-scoped payment ledger with masked references and partial/full refund modal.
 */
export function PaymentsTab() {
  const [rows, setRows] = useState<PaymentRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const [refundTarget, setRefundTarget] = useState<PaymentRow | null>(null);
  const [refundAmount, setRefundAmount] = useState("");
  const [refundReason, setRefundReason] = useState("");
  const [refundError, setRefundError] = useState<string | null>(null);
  const [refunding, setRefunding] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await apiRequest<PaymentRow[]>("/manager/payments");
      setRows(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load payments");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  function openRefund(row: PaymentRow) {
    const remaining = Math.max(0, row.amount - (row.refunded_amount || 0));
    setRefundTarget(row);
    setRefundAmount(String(remaining));
    setRefundReason("");
    setRefundError(null);
  }

  async function submitRefund() {
    if (!refundTarget) return;
    if (refundReason.trim().length < 2) {
      setRefundError("Please enter a reason (at least 2 characters).");
      return;
    }
    const amt = Number(refundAmount);
    if (!Number.isFinite(amt) || amt <= 0) {
      setRefundError("Enter a valid refund amount.");
      return;
    }
    setRefunding(true);
    setRefundError(null);
    try {
      await apiRequest(`/manager/payments/${refundTarget.id}/refund`, {
        method: "POST",
        body: JSON.stringify({ reason: refundReason.trim(), amount: amt }),
      });
      setRefundTarget(null);
      setToast("Refund processed.");
      await load();
    } catch (err) {
      setRefundError(err instanceof ApiError ? err.message : "Refund failed");
    } finally {
      setRefunding(false);
    }
  }

  return (
    <div className="space-y-6">
      {toast && <Toast message={toast} />}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-3xl font-semibold text-navy-950">Payments</h1>
          <p className="mt-1 text-sm text-muted">
            Cashfree Payment Links in TEST mode, masked provider references, and refunds.
          </p>
        </div>
        <Button size="sm" variant="secondary" onClick={() => void load()}>
          <RefreshCw className="h-3.5 w-3.5" />
          <span>Refresh</span>
        </Button>
      </div>

      {error && (
        <Card className="border-danger/40 bg-danger/10 p-4 text-xs text-danger">{error}</Card>
      )}

      <Card className="overflow-x-auto p-0">
        {loading ? (
          <div className="space-y-3 p-6">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : rows.length === 0 ? (
          <div className="p-10 text-center text-sm text-muted">No online payments recorded yet.</div>
        ) : (
          <table className="w-full text-left text-xs">
            <thead className="border-b border-gold-500/20 bg-sand/50 text-[11px] uppercase tracking-wider text-muted">
              <tr>
                <th className="px-4 py-3">Booking</th>
                <th className="px-4 py-3">Amount</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Provider ref</th>
                <th className="px-4 py-3">Date</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gold-500/15">
              {rows.map((row) => (
                <tr key={row.id} className="hover:bg-sand/40">
                  <td className="px-4 py-3 font-mono font-semibold text-navy-950">
                    {row.booking_code}
                  </td>
                  <td className="px-4 py-3 font-mono">
                    <div>
                      {row.currency} {row.amount.toLocaleString()}
                    </div>
                    {row.converted_to_inr && (
                      <div className="text-[11px] text-muted">
                        ({row.display_currency} {row.display_amount.toLocaleString()})
                      </div>
                    )}
                  </td>
                  <td className="px-4 py-3">
                    <Badge tone={STATUS_TONE[row.status]}>{row.status}</Badge>
                  </td>
                  <td className="px-4 py-3 font-mono text-muted">{row.provider_ref}</td>
                  <td className="px-4 py-3 text-muted">
                    {row.created_at ? new Date(row.created_at).toLocaleString() : "—"}
                  </td>
                  <td className="px-4 py-3 text-right">
                    {(row.status === "paid" || row.status === "refund_pending") && (
                      <Button size="sm" variant="secondary" onClick={() => openRefund(row)}>
                        <RotateCcw className="h-3.5 w-3.5" />
                        <span>Refund</span>
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <Modal
        open={Boolean(refundTarget)}
        onClose={() => setRefundTarget(null)}
        title={refundTarget ? `Refund ${refundTarget.booking_code}` : "Refund"}
        subtitle={
          refundTarget
            ? `Paid ${refundTarget.currency} ${refundTarget.amount.toLocaleString()} · Ref ${refundTarget.provider_ref}`
            : undefined
        }
      >
        {refundTarget && (
          <div className="space-y-4 text-xs">
            <Input
              label={`Refund amount (${refundTarget.currency})`}
              tone="dark"
              type="number"
              step="0.01"
              value={refundAmount}
              onChange={(e) => {
                setRefundAmount(e.target.value);
                if (refundError) setRefundError(null);
              }}
            />
            <Input
              label="Reason (required)"
              tone="dark"
              value={refundReason}
              onChange={(e) => {
                setRefundReason(e.target.value);
                if (refundError) setRefundError(null);
              }}
              placeholder="Guest cancelled outside window / goodwill refund"
            />
            {refundError && (
              <p className="rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-rose-200">
                {refundError}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <Button variant="secondary" size="sm" onClick={() => setRefundTarget(null)}>
                Cancel
              </Button>
              <Button size="sm" disabled={refunding} onClick={() => void submitRefund()}>
                {refunding ? "Refunding..." : "Confirm refund"}
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
