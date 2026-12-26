import { useAuth } from "../../context/AuthContext";
import { RefreshCw, Search } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, EmptyState, Input, Modal, Table, Toast } from "../ui";
import { ApiError, apiRequest } from "../../lib/api";
import { formatStayRange } from "../../lib/dates";

type BookingStatus = "held" | "confirmed" | "cancelled" | "expired";

interface BookingRow {
  id: string;
  code: string;
  status: BookingStatus;
  room_type: string;
  room_number: string;
  check_in: string;
  check_out: string;
  nights: number;
  adults: number;
  children: number;
  guest_name: string;
  guest_email: string;
  guest_phone: string;
  arrival_time: string | null;
  special_requests: string;
  price_snapshot: {
    currency?: string;
    total?: number;
    subtotal?: number;
    tax_lines?: { name: string; percent: number; amount: number }[];
    per_night_fee?: { name: string; total_amount: number } | null;
  };
  policy_snapshot: { policy_text?: string };
  hold_expires_at: string | null;
  cancel_reason: string | null;
  late_cancellation: boolean;
  payment_method?: string | null;
  payment_status?: string | null;
  source?: "web" | "concierge";
  modifications?: {
    type: string;
    old_check_out: string;
    new_check_out: string;
    extra_nights?: number;
    unused_nights?: number;
    amount?: number;
    currency?: string;
    at: string;
  }[];
  created_at: string | null;
}

interface EmailEventItem {
  id: string;
  type: string;
  status: string;
  error: string | null;
  recipient_masked: string;
  subject: string;
  created_at: string | null;
}

interface BookingDetail {
  booking: BookingRow;
  audit: { id: string; action: string; actor_role: string; note: string; timestamp: string | null }[];
  email_events?: EmailEventItem[];
  refund_quote?: { refund_amount: number; currency: string; is_late: boolean };
}

const STATUS_TONE: Record<BookingStatus, "warning" | "success" | "danger" | "neutral"> = {
  held: "warning",
  confirmed: "success",
  cancelled: "danger",
  expired: "neutral",
};

/**
 * Manager Bookings page with status tabs, filters, detail view, audit trail, Release hold, and Cancel booking.
 */
export function BookingsTab() {
  const currency = useAuth().user?.hotel_currency || "";
  const [statusTab, setStatusTab] = useState<BookingStatus>("held");
  const [codeFilter, setCodeFilter] = useState("");
  const [roomTypeFilter, setRoomTypeFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [sourceFilter, setSourceFilter] = useState<"" | "web" | "concierge">("");
  const [rows, setRows] = useState<BookingRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const [detail, setDetail] = useState<BookingDetail | null>(null);
  const [actionReason, setActionReason] = useState("");
  const [refundChoice, setRefundChoice] = useState<"policy" | "full" | "none">("policy");
  const [actionError, setActionError] = useState<string | null>(null);
  const [acting, setActing] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const params = new URLSearchParams({ status: statusTab });
      if (codeFilter.trim()) params.set("code", codeFilter.trim());
      if (roomTypeFilter.trim()) params.set("room_type", roomTypeFilter.trim());
      if (dateFrom) params.set("date_from", dateFrom);
      if (dateTo) params.set("date_to", dateTo);
      if (sourceFilter) params.set("source", sourceFilter);
      const res = await apiRequest<BookingRow[]>(`/manager/bookings?${params.toString()}`);
      setRows(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load bookings");
    } finally {
      setLoading(false);
    }
  }, [statusTab, codeFilter, roomTypeFilter, dateFrom, dateTo, sourceFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  async function openDetail(id: string) {
    try {
      const res = await apiRequest<BookingDetail>(`/manager/bookings/${id}`);
      setDetail(res);
      setActionReason("");
      setActionError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to load booking detail");
    }
  }

  async function runAction(kind: "release" | "cancel") {
    if (!detail || actionReason.trim().length < 2) {
      setActionError("Please enter a reason (at least 2 characters).");
      return;
    }
    setActing(true);
    setActionError(null);
    try {
      const res = await apiRequest<BookingDetail>(
        `/manager/bookings/${detail.booking.id}/${kind}`,
        {
          method: "POST",
          body: JSON.stringify({
            reason: actionReason.trim(),
            ...(kind === "cancel" ? { refund_choice: refundChoice } : {}),
          }),
        },
      );
      setDetail(res);
      setActionReason("");
      setToast(kind === "release" ? "Hold released." : "Booking cancelled.");
      await load();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Action failed");
    } finally {
      setActing(false);
    }
  }

  async function runBookingUtility(
    endpoint: "resend-confirmation" | "regenerate-links" | "checkout" | "settle-balance",
    msg: string,
  ) {
    if (!detail) return;
    setActing(true);
    setActionError(null);
    try {
      const res = await apiRequest<BookingDetail>(
        `/manager/bookings/${detail.booking.id}/${endpoint}`,
        { method: "POST" },
      );
      if (endpoint === "checkout" || endpoint === "settle-balance") {
        await openDetail(detail.booking.id);
      } else {
        setDetail(res);
      }
      setToast(msg);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Action failed");
    } finally {
      setActing(false);
    }
  }

  return (
    <div className="space-y-6">
      {toast && <Toast message={toast} />}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-3xl font-semibold text-navy-950">Bookings</h1>
          <p className="mt-1 text-sm text-muted">
            Track 15-minute holds, confirmed bookings, cancellations, and expired holds.
          </p>
        </div>
        <Button size="sm" variant="secondary" onClick={() => void load()}>
          <RefreshCw className="h-3.5 w-3.5" />
          <span>Refresh</span>
        </Button>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {(["held", "confirmed", "cancelled", "expired"] as const).map((st) => (
          <button
            key={st}
            type="button"
            onClick={() => setStatusTab(st)}
            className={`rounded-full px-4 py-1.5 text-xs font-medium capitalize transition ${
              statusTab === st
                ? "bg-gold-500 font-semibold text-navy-950"
                : "border border-line text-muted hover:text-ink"
            }`}
          >
            {st}
          </button>
        ))}
      </div>

      <Card className="p-4">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Input
            label="Booking code"
            value={codeFilter}
            onChange={(e) => setCodeFilter(e.target.value)}
            placeholder="TMM-..."
          />
          <Input
            label="Room type"
            value={roomTypeFilter}
            onChange={(e) => setRoomTypeFilter(e.target.value)}
            placeholder="Deluxe Suite"
          />
          <Input
            label="Check-in from"
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
          />
          <Input
            label="Check-out to"
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
          />
          <div>
            <label className="mb-1.5 block text-xs font-medium text-navy-950">Source</label>
            <select
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value as "" | "web" | "concierge")}
              className="w-full rounded-xl border border-navy-950/15 bg-white px-3 py-2.5 text-sm text-navy-950 focus:border-gold-500 focus:outline-none"
            >
              <option value="">All sources</option>
              <option value="web">Web</option>
              <option value="concierge">Concierge</option>
            </select>
          </div>
        </div>
      </Card>

      {error && (
        <div className="rounded-xl border border-danger/30 bg-danger/10 px-4 py-3 text-sm text-danger">
          {error}
        </div>
      )}

      <Card>
        {loading ? (
          <div className="py-6 text-sm text-muted">Loading bookings...</div>
        ) : rows.length === 0 ? (
          <EmptyState
            title={`No ${statusTab} bookings`}
            description="Adjust your filters or check another status tab."
          />
        ) : (
          <Table>
            <thead className="bg-sand text-muted">
              <tr>
                <th className="px-3 py-2.5 font-medium">Code</th>
                <th className="px-3 py-2.5 font-medium">Guest</th>
                <th className="px-3 py-2.5 font-medium">Room</th>
                <th className="px-3 py-2.5 font-medium">Dates</th>
                <th className="px-3 py-2.5 font-medium">Total</th>
                <th className="px-3 py-2.5 font-medium">Status</th>
                <th className="px-3 py-2.5 font-medium">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rows.map((b) => (
                <tr key={b.id} className="hover:bg-ivory/60">
                  <td className="px-3 py-2.5 font-mono font-semibold text-navy-950">{b.code}</td>
                  <td className="px-3 py-2.5">
                    <div className="font-medium text-ink">{b.guest_name}</div>
                    <div className="font-mono text-[11px] text-muted">{b.guest_email}</div>
                  </td>
                  <td className="px-3 py-2.5">
                    <div>{b.room_type}</div>
                    <div className="font-mono text-[11px] text-muted">Room {b.room_number}</div>
                  </td>
                  <td className="px-3 py-2.5 font-mono text-xs">
                    {formatStayRange(b.check_in, b.check_out, b.nights)}
                  </td>
                  <td className="px-3 py-2.5 font-mono text-xs font-semibold">
                    {b.price_snapshot.currency || currency}{" "}
                    {Number(b.price_snapshot.total || 0).toLocaleString()}
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="flex flex-wrap gap-1">
                      <Badge tone={STATUS_TONE[b.status]}>{b.status}</Badge>
                      {b.source === "concierge" && <Badge tone="gold">concierge</Badge>}
                      {b.payment_method === "pay_at_hotel" && (
                        <Badge tone="neutral">Pay at hotel (legacy)</Badge>
                      )}
                      {b.late_cancellation && <Badge tone="warning">Late cancel</Badge>}
                    </div>
                  </td>
                  <td className="px-3 py-2.5">
                    <Button size="sm" variant="secondary" onClick={() => void openDetail(b.id)}>
                      <Search className="h-3.5 w-3.5" />
                      <span>Details</span>
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>

      <Modal
        open={Boolean(detail)}
        onClose={() => {
          setDetail(null);
          setActionError(null);
        }}
        title={detail ? `Booking ${detail.booking.code}` : "Booking"}
        subtitle={
          detail
            ? `${detail.booking.room_type} · Room ${detail.booking.room_number} · ${formatStayRange(detail.booking.check_in, detail.booking.check_out, detail.booking.nights)}`
            : undefined
        }
      >
        {detail && (
          <div className="space-y-4 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={STATUS_TONE[detail.booking.status]}>{detail.booking.status}</Badge>
              {detail.booking.late_cancellation && <Badge tone="warning">Late cancellation</Badge>}
            </div>

            <div className="rounded-xl border border-gold-500/20 bg-navy-950/60 p-3 space-y-1">
              <div>
                <span className="text-slate-400">Guest: </span>
                <span className="font-semibold text-ivory">{detail.booking.guest_name}</span>
              </div>
              <div className="font-mono text-slate-300">
                {detail.booking.guest_email} · {detail.booking.guest_phone}
              </div>
              {detail.booking.arrival_time && (
                <div className="text-slate-300">Arrival: {detail.booking.arrival_time}</div>
              )}
              {detail.booking.special_requests && (
                <div className="text-slate-300">Requests: {detail.booking.special_requests}</div>
              )}
              {detail.booking.cancel_reason && (
                <div className="text-rose-200">Cancel reason: {detail.booking.cancel_reason}</div>
              )}
            </div>

            <div className="rounded-xl border border-gold-500/20 bg-navy-950/60 p-3 space-y-1">
              <div className="font-semibold text-gold-300">Frozen price snapshot</div>
              <div className="flex justify-between">
                <span>Subtotal ({detail.booking.nights} nights)</span>
                <span className="font-mono">
                  {detail.booking.price_snapshot.currency}{" "}
                  {Number(detail.booking.price_snapshot.subtotal || 0).toLocaleString()}
                </span>
              </div>
              {(detail.booking.price_snapshot.tax_lines || []).map((t) => (
                <div key={t.name} className="flex justify-between text-slate-300">
                  <span>
                    {t.name} ({t.percent}%)
                  </span>
                  <span className="font-mono">
                    {detail.booking.price_snapshot.currency} {t.amount.toLocaleString()}
                  </span>
                </div>
              ))}
              {detail.booking.price_snapshot.per_night_fee && (
                <div className="flex justify-between text-slate-300">
                  <span>{detail.booking.price_snapshot.per_night_fee.name}</span>
                  <span className="font-mono">
                    {detail.booking.price_snapshot.currency}{" "}
                    {detail.booking.price_snapshot.per_night_fee.total_amount.toLocaleString()}
                  </span>
                </div>
              )}
              <div className="flex justify-between border-t border-gold-500/20 pt-1 font-semibold text-ivory">
                <span>Total</span>
                <span className="font-mono">
                  {detail.booking.price_snapshot.currency}{" "}
                  {Number(detail.booking.price_snapshot.total || 0).toLocaleString()}
                </span>
              </div>
            </div>

            {(detail.booking.status === "held" || detail.booking.status === "confirmed") && (
              <div className="space-y-2 border-t border-gold-500/20 pt-3">
                <Input
                  label="Reason (required)"
                  tone="dark"
                  value={actionReason}
                  onChange={(e) => {
                    setActionReason(e.target.value);
                    if (actionError) setActionError(null);
                  }}
                  placeholder="Guest called to release hold / cancel"
                />
                {detail.booking.payment_status === "paid" && (
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-slate-300">
                      Refund choice on cancel
                    </label>
                    <select
                      value={refundChoice}
                      onChange={(e) =>
                        setRefundChoice(e.target.value as "policy" | "full" | "none")
                      }
                      className="w-full rounded-xl border border-gold-500/25 bg-navy-950 px-3 py-2 text-xs text-ivory focus:border-gold-400 focus:outline-none"
                    >
                      <option value="policy">
                        Per policy ({detail.refund_quote?.currency || "INR"}{" "}
                        {(detail.refund_quote?.refund_amount ?? 0).toLocaleString()})
                      </option>
                      <option value="full">Full refund</option>
                      <option value="none">No refund</option>
                    </select>
                  </div>
                )}
                {actionError && (
                  <p className="rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-rose-200">
                    {actionError}
                  </p>
                )}
                <div className="flex flex-wrap gap-2">
                  {detail.booking.status === "held" && (
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={acting}
                      onClick={() => void runAction("release")}
                    >
                      Release hold
                    </Button>
                  )}
                  <Button
                    size="sm"
                    disabled={acting}
                    onClick={() => void runAction("cancel")}
                    className="bg-danger text-ivory border-danger"
                  >
                    Cancel booking
                  </Button>
                  {detail.booking.status === "confirmed" && (
                    <>
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={acting}
                        onClick={() =>
                          void runBookingUtility("resend-confirmation", "Confirmation email queued.")
                        }
                      >
                        Resend confirmation
                      </Button>
                      <Button
                        size="sm"
                        disabled={acting}
                        onClick={() =>
                          void runBookingUtility("checkout", "Guest checked out and turnover task created.")
                        }
                      >
                        Check out guest
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={acting}
                        onClick={() =>
                          void runBookingUtility("settle-balance", "Balance marked settled at front desk.")
                        }
                      >
                        Settle balance
                      </Button>
                    </>
                  )}
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={acting}
                    onClick={() =>
                      void runBookingUtility(
                        "regenerate-links",
                        "Links regenerated (old links revoked).",
                      )
                    }
                  >
                    Regenerate links
                  </Button>
                </div>
              </div>
            )}

            <div className="space-y-1.5 border-t border-gold-500/20 pt-3">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-gold-300">
                Email log
              </div>
              {!detail.email_events || detail.email_events.length === 0 ? (
                <div className="text-slate-400">No emails recorded yet.</div>
              ) : (
                detail.email_events.map((em) => (
                  <div
                    key={em.id}
                    className="rounded-lg border border-gold-500/15 bg-navy-950/60 p-2"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-gold-200">{em.type}</span>
                      <Badge
                        tone={
                          em.status === "sent"
                            ? "success"
                            : em.status === "failed"
                              ? "danger"
                              : "warning"
                        }
                      >
                        {em.status}
                      </Badge>
                    </div>
                    <div className="mt-0.5 text-slate-300">
                      {em.recipient_masked} · {em.subject}
                    </div>
                    {em.error && <div className="mt-0.5 text-rose-300">{em.error}</div>}
                  </div>
                ))
              )}
            </div>

            {detail.booking.modifications && detail.booking.modifications.length > 0 && (
              <div className="space-y-1.5 border-t border-gold-500/20 pt-3">
                <div className="font-semibold uppercase tracking-wider text-gold-300">Stay modifications</div>
                <ul className="space-y-1 text-xs">
                  {detail.booking.modifications.map((m, idx) => (
                    <li key={idx} className="rounded-lg border border-gold-500/20 bg-navy-900/50 px-2.5 py-1.5 text-slate-200">
                      <span className="font-semibold capitalize text-gold-300">{m.type.replace("_", " ")}</span>:{" "}
                      {m.old_check_out} → {m.new_check_out}
                      {m.amount !== undefined ? ` (${m.currency || ""} ${m.amount})` : ""}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="space-y-2 border-t border-gold-500/20 pt-3">
              <div className="font-semibold uppercase tracking-wider text-gold-300">Audit trail</div>
              {detail.audit.length === 0 ? (
                <div className="text-slate-400">No audit events recorded.</div>
              ) : (
                <ul className="space-y-1.5">
                  {detail.audit.map((ev) => (
                    <li
                      key={ev.id}
                      className="rounded-xl border border-gold-500/15 bg-navy-950/60 px-3 py-2"
                    >
                      <div className="flex justify-between text-[11px] text-gold-300">
                        <span className="font-mono">{ev.action}</span>
                        <span className="text-slate-400">
                          {ev.timestamp ? new Date(ev.timestamp).toLocaleString() : ""}
                        </span>
                      </div>
                      <div className="mt-0.5 text-slate-300">{ev.note}</div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
