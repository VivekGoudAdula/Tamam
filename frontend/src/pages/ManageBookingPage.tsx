import {
  AlertTriangle,
  CalendarPlus,
  CheckCircle2,
  Clock,
  Mail,
  MessageSquare,
  Phone,
  XCircle,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Badge, Button, Card, Input, Modal, Skeleton } from "../components/ui";
import { API_URL } from "../lib/api";
import { formatStayRange } from "../lib/dates";

interface ManageBookingPayload {
  booking: {
    id: string;
    code: string;
    status: "held" | "confirmed" | "cancelled" | "expired";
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
      subtotal?: number;
      tax_lines?: { name: string; percent: number; amount: number }[];
      per_night_fee?: { name: string; total_amount: number } | null;
      total?: number;
    };
    policy_snapshot: { policy_text?: string };
    payment_status?: string | null;
    payment_method?: string | null;
    late_cancellation: boolean;
    cancel_reason: string | null;
  };
  hotel: {
    name: string;
    slug: string;
    address: string;
    city: string;
    country: string;
    phone: string;
    timezone: string;
    check_in_time: string;
    check_out_time: string;
  };
  payment?: {
    provider_ref: string;
    amount: number;
    currency: string;
    status: string;
    refunded_amount: number;
  } | null;
  refund_quote: {
    can_cancel: boolean;
    cannot_cancel_reason: string | null;
    is_late: boolean;
    paid_amount: number;
    refund_amount: number;
    currency: string;
    rule: string;
    deadline: string | null;
    policy_text: string;
  };
  stay_url: string | null;
}

/**
 * Public booking management page (/b/:token): timeline, .ics, resend email, refund quote, and cancel.
 */
export function ManageBookingPage() {
  const { token = "" } = useParams<{ token: string }>();
  const [data, setData] = useState<ManageBookingPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [resendMsg, setResendMsg] = useState<string | null>(null);
  const [resending, setResending] = useState(false);

  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelReason, setCancelReason] = useState("");
  const [cancelling, setCancelling] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await fetch(`${API_URL}/public/manage/${encodeURIComponent(token)}`);
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || "Booking not found");
      }
      setData((await res.json()) as ManageBookingPayload);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Booking not found");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleResend() {
    setResending(true);
    setResendMsg(null);
    setError(null);
    try {
      const res = await fetch(`${API_URL}/public/manage/${encodeURIComponent(token)}/resend`, {
        method: "POST",
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || "Unable to resend confirmation");
      }
      setResendMsg("Confirmation email queued.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Resend failed");
    } finally {
      setResending(false);
    }
  }

  async function handleCancel() {
    setCancelling(true);
    setError(null);
    try {
      const res = await fetch(`${API_URL}/public/manage/${encodeURIComponent(token)}/cancel`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: cancelReason.trim() }),
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || "Cancellation failed");
      }
      setData((await res.json()) as ManageBookingPayload);
      setCancelOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Cancellation failed");
    } finally {
      setCancelling(false);
    }
  }

  if (loading) {
    return (
      <main className="min-h-screen bg-navy-950 p-6 text-ivory">
        <div className="mx-auto max-w-2xl space-y-4">
          <Skeleton className="h-16 w-48 rounded-2xl" />
          <Skeleton className="h-80 w-full rounded-2xl" />
        </div>
      </main>
    );
  }

  if (!data) {
    return (
      <main className="flex min-h-screen flex-col items-center justify-center bg-navy-950 p-6 text-center text-ivory">
        <h1 className="font-display text-3xl font-semibold">Booking not found</h1>
        <p className="mt-2 text-sm text-slate-300">{error || "This booking link is invalid or revoked."}</p>
        <Link to="/" className="mt-6">
          <Button>Return to Tamam</Button>
        </Link>
      </main>
    );
  }

  const { booking, hotel, payment, refund_quote: quote, stay_url: stayUrl } = data;
  const timelineSteps = [
    { label: "Held", done: true },
    {
      label: "Paid",
      done: booking.payment_status === "paid" || booking.payment_status === "refunded",
    },
    { label: "Confirmed", done: booking.status === "confirmed" || booking.status === "cancelled" },
    {
      label: booking.payment_status === "refunded" ? "Cancelled & Refunded" : "Cancelled",
      done: booking.status === "cancelled",
      isCancel: true,
    },
  ];

  return (
    <main className="min-h-screen bg-navy-950 px-4 py-10 text-ivory sm:px-6">
      <div className="mx-auto max-w-2xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-widest text-gold-300">
              {hotel.name} · {hotel.city}
            </p>
            <h1 className="mt-1 font-display text-3xl font-semibold text-ivory sm:text-4xl">
              Manage Booking {booking.code}
            </h1>
          </div>
          <Badge
            tone={
              booking.status === "confirmed"
                ? "success"
                : booking.status === "cancelled"
                  ? "danger"
                  : "warning"
            }
          >
            {booking.status}
          </Badge>
        </div>

        {error && (
          <div className="rounded-xl border border-danger/40 bg-danger/15 px-4 py-3 text-xs text-rose-200">
            {error}
          </div>
        )}
        {resendMsg && (
          <div className="rounded-xl border border-success/40 bg-success/15 px-4 py-3 text-xs text-emerald-200">
            {resendMsg}
          </div>
        )}

        {/* Status timeline */}
        <Card tone="dark" className="p-5">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-gold-300">
            Booking timeline
          </h2>
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {timelineSteps.map((step) => (
              <div
                key={step.label}
                className={`flex items-center gap-2 rounded-xl border px-3 py-2 text-xs ${
                  step.done
                    ? step.isCancel
                      ? "border-danger/40 bg-danger/10 text-rose-200"
                      : "border-success/40 bg-success/10 text-emerald-200"
                    : "border-gold-500/15 bg-navy-950/40 text-slate-400"
                }`}
              >
                {step.done ? (
                  step.isCancel ? (
                    <XCircle className="h-4 w-4 shrink-0" />
                  ) : (
                    <CheckCircle2 className="h-4 w-4 shrink-0" />
                  )
                ) : (
                  <Clock className="h-4 w-4 shrink-0" />
                )}
                <span className="font-medium">{step.label}</span>
              </div>
            ))}
          </div>
        </Card>

        {/* Actions: Stay link, Calendar, Resend email */}
        <div className="flex flex-wrap gap-3">
          {stayUrl && booking.status === "confirmed" && (
            <a href={stayUrl}>
              <Button>
                <MessageSquare className="h-4 w-4" />
                <span>Your stay</span>
              </Button>
            </a>
          )}
          <a href={`${API_URL}/public/manage/${encodeURIComponent(token)}/ics`}>
            <Button variant="secondary">
              <CalendarPlus className="h-4 w-4" />
              <span>Add to calendar</span>
            </Button>
          </a>
          {booking.status === "confirmed" && booking.payment_status === "paid" && (
            <Button variant="secondary" disabled={resending} onClick={() => void handleResend()}>
              <Mail className="h-4 w-4" />
              <span>{resending ? "Sending..." : "Resend confirmation email"}</span>
            </Button>
          )}
        </div>

        {/* Summary */}
        <Card tone="dark" className="space-y-4">
          <h2 className="font-display text-2xl font-semibold text-ivory">Stay Summary</h2>
          <div className="grid gap-3 text-xs sm:grid-cols-2">
            <div>
              <div className="text-slate-400">Room</div>
              <div className="font-semibold text-ivory">
                {booking.room_type} (Room {booking.room_number})
              </div>
            </div>
            <div>
              <div className="text-slate-400">Dates</div>
              <div className="font-mono text-ivory">
                {formatStayRange(booking.check_in, booking.check_out, booking.nights)}
              </div>
            </div>
            <div>
              <div className="text-slate-400">Guest</div>
              <div className="text-ivory">{booking.guest_name}</div>
            </div>
            <div>
              <div className="text-slate-400">Check-in / Check-out</div>
              <div className="font-mono text-ivory">
                {hotel.check_in_time} / {hotel.check_out_time} ({hotel.timezone})
              </div>
            </div>
          </div>

          {payment && (
            <div className="border-t border-gold-500/20 pt-3 text-xs">
              <div className="flex justify-between">
                <span className="text-slate-400">Payment ({payment.status})</span>
                <span className="font-mono font-semibold text-gold-300">
                  {payment.currency} {payment.amount.toLocaleString()} · Ref {payment.provider_ref}
                </span>
              </div>
              {payment.refunded_amount > 0 && (
                <div className="mt-1 flex justify-between text-emerald-300">
                  <span>Refunded</span>
                  <span className="font-mono">
                    {payment.currency} {payment.refunded_amount.toLocaleString()}
                  </span>
                </div>
              )}
            </div>
          )}

          {/* Hotel Contact */}
          <div className="border-t border-gold-500/20 pt-3 text-xs text-slate-300">
            <div className="font-semibold text-ivory">{hotel.name}</div>
            <div>{[hotel.address, hotel.city, hotel.country].filter(Boolean).join(", ")}</div>
            {hotel.phone && (
              <div className="mt-1 inline-flex items-center gap-1.5 text-gold-300">
                <Phone className="h-3.5 w-3.5" />
                <span>{hotel.phone}</span>
              </div>
            )}
          </div>
        </Card>

        {/* Date change & Cancellation */}
        <Card tone="dark" className="space-y-4">
          <h2 className="font-display text-xl font-semibold text-ivory">Changes &amp; Cancellation</h2>
          <p className="text-xs text-slate-300">
            {quote.refund_amount > 0
              ? "To change dates, cancel and rebook."
              : "Need to adjust your stay? Contact the hotel directly."}
          </p>

          <div className="rounded-xl border border-gold-500/20 bg-navy-950/60 p-3 text-xs space-y-1">
            <div className="text-slate-300">{quote.policy_text}</div>
            {quote.can_cancel && (
              <div className="font-semibold text-gold-300">
                Refund if cancelled right now: {quote.currency} {quote.refund_amount.toLocaleString()}
                {quote.is_late ? " (late cancellation rule applies)" : " (full refund)"}
              </div>
            )}
            {!quote.can_cancel && quote.cannot_cancel_reason && (
              <div className="flex items-center gap-1.5 text-warning">
                <AlertTriangle className="h-3.5 w-3.5" />
                <span>{quote.cannot_cancel_reason}</span>
              </div>
            )}
          </div>

          {quote.can_cancel && (
            <Button
              size="sm"
              className="border-danger bg-danger text-ivory"
              onClick={() => setCancelOpen(true)}
            >
              Cancel booking
            </Button>
          )}
        </Card>
      </div>

      <footer className="mx-auto mt-10 max-w-2xl border-t border-gold-500/20 pt-5 text-center text-xs text-slate-400">
        Demo hotel · synthetic data
      </footer>

      <Modal
        open={cancelOpen}
        onClose={() => setCancelOpen(false)}
        title={`Cancel ${booking.code}?`}
        subtitle={
          quote.refund_amount > 0
            ? `An automatic refund of ${quote.currency} ${quote.refund_amount.toLocaleString()} will be issued.`
            : "No refund applies under the current cancellation policy."
        }
      >
        <div className="space-y-4 text-xs">
          <Input
            label="Reason (optional)"
            tone="dark"
            value={cancelReason}
            onChange={(e) => setCancelReason(e.target.value)}
            placeholder="Change of plans"
          />
          <div className="flex justify-end gap-2">
            <Button size="sm" variant="secondary" onClick={() => setCancelOpen(false)}>
              Keep booking
            </Button>
            <Button
              size="sm"
              disabled={cancelling}
              onClick={() => void handleCancel()}
              className="border-danger bg-danger text-ivory"
            >
              {cancelling ? "Cancelling..." : "Confirm cancellation"}
            </Button>
          </div>
        </div>
      </Modal>
    </main>
  );
}
