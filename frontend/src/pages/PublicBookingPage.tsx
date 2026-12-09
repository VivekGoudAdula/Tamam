import { AlertTriangle, CheckCircle2, Clock, XCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Badge, Button, Card, Skeleton } from "../components/ui";
import { API_URL } from "../lib/api";

interface PublicBookingPayload {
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
      nightly_rate?: number;
      nights?: number;
      subtotal?: number;
      tax_lines?: { name: string; percent: number; amount: number }[];
      per_night_fee?: { name: string; total_amount: number } | null;
      total?: number;
    };
    policy_snapshot: {
      pay_at_hotel_enabled?: boolean;
      policy_text?: string;
    };
    hold_expires_at: string | null;
    late_cancellation: boolean;
    would_be_late_cancellation: boolean;
    cancel_reason: string | null;
  };
  hotel: {
    name: string;
    slug: string;
    city: string;
    address: string;
    currency: string;
    check_in_time: string;
    check_out_time: string;
  };
}

function formatCountdown(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

/**
 * Public booking status, 15-minute hold countdown, pay-at-hotel confirmation, and cancellation page (/bookings/:token).
 */
export function PublicBookingPage() {
  const { token = "" } = useParams<{ token: string }>();
  const [data, setData] = useState<PublicBookingPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [acting, setActing] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await fetch(`${API_URL}/public/bookings/${encodeURIComponent(token)}`);
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || `Booking not found (${res.status})`);
      }
      setData((await res.json()) as PublicBookingPayload);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load booking");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (data?.booking.status !== "held") return;
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [data?.booking.status]);

  async function handleConfirm() {
    setActing(true);
    setError(null);
    try {
      const res = await fetch(
        `${API_URL}/public/bookings/${encodeURIComponent(token)}/confirm`,
        { method: "POST" },
      );
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || "Unable to confirm booking");
      }
      setData((await res.json()) as PublicBookingPayload);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Confirmation failed");
      await load();
    } finally {
      setActing(false);
    }
  }

  async function handleCancel() {
    setActing(true);
    setError(null);
    try {
      const res = await fetch(
        `${API_URL}/public/bookings/${encodeURIComponent(token)}/cancel`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reason: "Cancelled by guest" }),
        },
      );
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || "Unable to cancel booking");
      }
      setData((await res.json()) as PublicBookingPayload);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Cancellation failed");
    } finally {
      setActing(false);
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
        <p className="mt-2 text-sm text-slate-300">{error || "This booking link is invalid."}</p>
        <Link to="/" className="mt-6">
          <Button>Return to Tamam</Button>
        </Link>
      </main>
    );
  }

  const { booking, hotel } = data;
  const expiresMs = booking.hold_expires_at ? new Date(booking.hold_expires_at).getTime() : 0;
  const remainingMs = Math.max(0, expiresMs - nowMs);
  const isExpired =
    booking.status === "expired" || (booking.status === "held" && expiresMs > 0 && remainingMs === 0);

  return (
    <main className="min-h-screen bg-navy-950 px-4 py-10 text-ivory sm:px-6">
      <div className="mx-auto max-w-2xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-widest text-gold-300">
              {hotel.name} · {hotel.city}
            </p>
            <h1 className="mt-1 font-display text-3xl font-semibold text-ivory sm:text-4xl">
              Booking {booking.code}
            </h1>
          </div>
          <Badge
            tone={
              isExpired
                ? "neutral"
                : booking.status === "confirmed"
                  ? "success"
                  : booking.status === "cancelled"
                    ? "danger"
                    : "warning"
            }
          >
            {isExpired ? "expired" : booking.status}
          </Badge>
        </div>

        {error && (
          <div className="rounded-xl border border-danger/40 bg-danger/15 px-4 py-3 text-xs text-rose-200">
            {error}
          </div>
        )}

        {booking.status === "held" && !isExpired && (
          <Card tone="dark" className="card-gold-glow border-gold-500/50 p-5">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="flex items-center gap-3">
                <Clock className="h-6 w-6 text-gold-300" />
                <div>
                  <div className="text-sm font-semibold text-ivory">Room held for you</div>
                  <div className="text-xs text-slate-300">
                    Confirm before the timer runs out to lock in your stay.
                  </div>
                </div>
              </div>
              <div className="rounded-full border border-gold-500/40 bg-navy-950 px-4 py-1.5 font-mono text-xl font-bold text-gold-300">
                {formatCountdown(remainingMs)}
              </div>
            </div>
            <div className="mt-4 flex flex-wrap gap-3">
              {booking.policy_snapshot.pay_at_hotel_enabled !== false && (
                <Button disabled={acting} onClick={() => void handleConfirm()}>
                  {acting ? "Confirming..." : "Confirm booking (pay at hotel)"}
                </Button>
              )}
              <Button variant="secondary" disabled={acting} onClick={() => void handleCancel()}>
                Release hold
              </Button>
            </div>
          </Card>
        )}

        {isExpired && (
          <Card tone="dark" className="border-warning/40 p-5">
            <div className="flex items-start gap-3">
              <AlertTriangle className="mt-0.5 h-5 w-5 text-warning" />
              <div className="space-y-3">
                <div>
                  <div className="text-sm font-semibold text-ivory">Your hold has expired</div>
                  <p className="mt-1 text-xs text-slate-300">
                    The 15-minute hold window ended and the room has been released.
                  </p>
                </div>
                <Link to={`/h/${hotel.slug}`}>
                  <Button size="sm">Search again</Button>
                </Link>
              </div>
            </div>
          </Card>
        )}

        {booking.status === "confirmed" && (
          <Card tone="dark" className="border-success/40 p-5">
            <div className="flex items-start gap-3">
              <CheckCircle2 className="mt-0.5 h-5 w-5 text-success" />
              <div className="space-y-1">
                <div className="text-base font-semibold text-ivory">
                  Booking confirmed (Pay at hotel)
                </div>
                <p className="text-xs text-slate-300">
                  Your reservation {booking.code} for Room {booking.room_number} is confirmed.
                </p>
              </div>
            </div>
          </Card>
        )}

        {booking.status === "cancelled" && (
          <Card tone="dark" className="border-danger/40 p-5">
            <div className="flex items-start gap-3">
              <XCircle className="mt-0.5 h-5 w-5 text-danger" />
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-ivory">Booking cancelled</span>
                  {booking.late_cancellation && <Badge tone="warning">Late cancellation</Badge>}
                </div>
                {booking.cancel_reason && (
                  <p className="text-xs text-slate-300">{booking.cancel_reason}</p>
                )}
                <Link to={`/h/${hotel.slug}`} className="inline-block pt-1">
                  <Button size="sm" variant="secondary">
                    Search again
                  </Button>
                </Link>
              </div>
            </div>
          </Card>
        )}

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
                {booking.check_in} → {booking.check_out} ({booking.nights} nights)
              </div>
            </div>
            <div>
              <div className="text-slate-400">Guest</div>
              <div className="text-ivory">{booking.guest_name}</div>
            </div>
            <div>
              <div className="text-slate-400">Check-in / Check-out</div>
              <div className="text-ivory">
                {hotel.check_in_time} / {hotel.check_out_time}
              </div>
            </div>
          </div>

          <div className="space-y-1.5 border-t border-gold-500/20 pt-3 text-xs">
            <div className="flex justify-between text-slate-300">
              <span>Subtotal ({booking.nights} nights)</span>
              <span className="font-mono">
                {booking.price_snapshot.currency}{" "}
                {Number(booking.price_snapshot.subtotal || 0).toLocaleString()}
              </span>
            </div>
            {(booking.price_snapshot.tax_lines || []).map((t) => (
              <div key={t.name} className="flex justify-between text-slate-400">
                <span>
                  {t.name} ({t.percent}%)
                </span>
                <span className="font-mono">
                  {booking.price_snapshot.currency} {t.amount.toLocaleString()}
                </span>
              </div>
            ))}
            {booking.price_snapshot.per_night_fee && (
              <div className="flex justify-between text-slate-400">
                <span>{booking.price_snapshot.per_night_fee.name}</span>
                <span className="font-mono">
                  {booking.price_snapshot.currency}{" "}
                  {booking.price_snapshot.per_night_fee.total_amount.toLocaleString()}
                </span>
              </div>
            )}
            <div className="flex justify-between border-t border-gold-500/20 pt-2 text-sm font-semibold text-ivory">
              <span>Total</span>
              <span className="font-mono text-gold-300">
                {booking.price_snapshot.currency}{" "}
                {Number(booking.price_snapshot.total || 0).toLocaleString()}
              </span>
            </div>
          </div>

          {booking.policy_snapshot.policy_text && (
            <p className="rounded-xl border border-gold-500/20 bg-navy-950/60 px-3 py-2 text-[11px] text-slate-300">
              {booking.policy_snapshot.policy_text}
            </p>
          )}

          {booking.status === "confirmed" && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-gold-500/20 pt-3">
              {booking.would_be_late_cancellation ? (
                <span className="text-[11px] text-warning">
                  Past free-cancellation window (cancelling now will be flagged as late cancellation).
                </span>
              ) : (
                <span className="text-[11px] text-slate-400">Free cancellation still available.</span>
              )}
              <Button size="sm" variant="secondary" disabled={acting} onClick={() => void handleCancel()}>
                Cancel booking
              </Button>
            </div>
          )}
        </Card>
      </div>
    </main>
  );
}
