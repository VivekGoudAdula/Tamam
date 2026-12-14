import { Calendar, CheckCircle2, Clock, MapPin, Phone, Users, XCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Badge, Button, Card } from "../components/ui";
import { apiRequest } from "../lib/api";

interface PublicTableBooking {
  id: string;
  code: string;
  restaurant_id: string;
  restaurant_name: string;
  date: string;
  time: string;
  party_size: number;
  guest_name: string;
  guest_email: string;
  guest_phone: string;
  notes: string;
  status: string;
  approval_needed: boolean;
  cancel_cutoff_hours: number;
  can_cancel: boolean;
  decline_reason?: string | null;
  cancel_reason?: string | null;
  hotel: {
    name: string;
    slug: string;
    address: string;
    phone: string;
    timezone: string;
  };
}

const STATUS_BADGE: Record<string, "success" | "warning" | "danger" | "neutral" | "gold"> = {
  confirmed: "success",
  requested: "warning",
  seated: "gold",
  completed: "neutral",
  declined: "danger",
  cancelled: "danger",
  no_show: "danger",
};

/**
 * Public /t/:token page for guests to view or cancel a restaurant table booking.
 */
export function ManageTableBookingPage() {
  const { token } = useParams<{ token: string }>();
  const [booking, setBooking] = useState<PublicTableBooking | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelReason, setCancelReason] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const [actionError, setActionError] = useState("");

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError("");
    try {
      const res = await apiRequest<PublicTableBooking>(`/public/table-bookings/${token}`);
      setBooking(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Table reservation not found.");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleCancel() {
    if (!token) return;
    setCancelling(true);
    setActionError("");
    try {
      const updated = await apiRequest<PublicTableBooking>(`/public/table-bookings/${token}/cancel`, {
        method: "POST",
        body: JSON.stringify({ reason: cancelReason }),
      });
      setBooking(updated);
      setCancelOpen(false);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not cancel reservation.");
    } finally {
      setCancelling(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#070E1A] px-4 py-10 text-ink">
      <div className="mx-auto max-w-xl space-y-6">
        <div className="flex items-center justify-between">
          <Link to="/" className="font-serif text-xl font-bold text-ink">
            Tamam <span className="text-gold">تمام</span>
          </Link>
          {booking?.hotel.slug && (
            <Link to={`/h/${booking.hotel.slug}`} className="text-xs text-gold hover:underline">
              Back to {booking.hotel.name}
            </Link>
          )}
        </div>

        {loading && (
          <Card className="p-6">
            <div className="h-6 w-48 animate-pulse rounded bg-white/10" />
            <div className="mt-4 h-24 animate-pulse rounded bg-white/5" />
          </Card>
        )}

        {!loading && error && (
          <Card className="p-6 text-center">
            <XCircle className="mx-auto h-10 w-10 text-danger" />
            <h1 className="mt-3 font-serif text-xl text-ink">Reservation not found</h1>
            <p className="mt-1 text-sm text-muted">{error}</p>
          </Card>
        )}

        {!loading && booking && (
          <Card className="space-y-5 border border-gold/30 p-6">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="text-xs uppercase tracking-[0.2em] text-gold">{booking.hotel.name}</p>
                <h1 className="mt-1 font-serif text-2xl font-semibold text-ink">
                  {booking.restaurant_name}
                </h1>
                <p className="text-xs text-muted">Reservation code: {booking.code}</p>
              </div>
              <Badge tone={STATUS_BADGE[booking.status] || "neutral"}>
                {booking.status.replace("_", " ")}
              </Badge>
            </div>

            {booking.status === "confirmed" && (
              <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 text-sm text-emerald-200">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                <span>Your table is confirmed. We look forward to welcoming you.</span>
              </div>
            )}

            {booking.status === "requested" && (
              <div className="flex items-center gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5 text-sm text-amber-200">
                <Clock className="h-4 w-4 shrink-0" />
                <span>Request received — the restaurant team will confirm shortly.</span>
              </div>
            )}

            {booking.status === "declined" && booking.decline_reason && (
              <div className="rounded-xl border border-danger/30 bg-danger/10 px-3.5 py-2.5 text-sm text-red-200">
                Declined: {booking.decline_reason}
              </div>
            )}

            {booking.status === "cancelled" && booking.cancel_reason && (
              <div className="rounded-xl border border-line bg-white/5 px-3.5 py-2.5 text-sm text-muted">
                Cancelled: {booking.cancel_reason}
              </div>
            )}

            <div className="grid gap-3 rounded-xl border border-line bg-white/5 p-4 text-sm sm:grid-cols-2">
              <div className="flex items-center gap-2 text-ink">
                <Calendar className="h-4 w-4 text-gold" />
                <span>{booking.date}</span>
              </div>
              <div className="flex items-center gap-2 text-ink">
                <Clock className="h-4 w-4 text-gold" />
                <span>{booking.time}</span>
              </div>
              <div className="flex items-center gap-2 text-ink">
                <Users className="h-4 w-4 text-gold" />
                <span>{booking.party_size} guests</span>
              </div>
              <div className="text-ink">Guest: {booking.guest_name}</div>
              {booking.notes && (
                <div className="sm:col-span-2 text-xs text-muted">Notes: {booking.notes}</div>
              )}
            </div>

            <div className="space-y-1 text-xs text-muted">
              {booking.hotel.address && (
                <p className="flex items-center gap-1.5">
                  <MapPin className="h-3.5 w-3.5 text-gold" /> {booking.hotel.address}
                </p>
              )}
              {booking.hotel.phone && (
                <p className="flex items-center gap-1.5">
                  <Phone className="h-3.5 w-3.5 text-gold" /> {booking.hotel.phone}
                </p>
              )}
              <p>
                Free cancellation is available up to {booking.cancel_cutoff_hours} hours before your reservation time.
              </p>
            </div>

            {actionError && (
              <p className="rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-red-200">
                {actionError}
              </p>
            )}

            {booking.can_cancel && !cancelOpen && (
              <Button variant="secondary" className="border-danger/40 text-red-200 hover:bg-danger/20" onClick={() => setCancelOpen(true)}>
                Cancel table reservation
              </Button>
            )}

            {!booking.can_cancel && ["requested", "confirmed"].includes(booking.status) && (
              <p className="text-xs text-amber-200">
                Online cancellation closes {booking.cancel_cutoff_hours} hours before your reservation. Please call the restaurant to make changes.
              </p>
            )}

            {cancelOpen && (
              <div className="space-y-3 rounded-xl border border-danger/30 bg-danger/5 p-4">
                <p className="text-sm font-medium text-ink">Confirm cancellation?</p>
                <input
                  type="text"
                  value={cancelReason}
                  onChange={(e) => setCancelReason(e.target.value)}
                  placeholder="Optional reason..."
                  className="w-full rounded-lg border border-line bg-[#0B1426] px-3 py-2 text-sm text-ink"
                />
                <div className="flex gap-2">
                  <Button variant="secondary" className="border-danger/40 text-red-200 hover:bg-danger/20" size="sm" disabled={cancelling} onClick={() => void handleCancel()}>
                    {cancelling ? "Cancelling..." : "Confirm cancel"}
                  </Button>
                  <Button variant="secondary" size="sm" onClick={() => setCancelOpen(false)}>
                    Keep reservation
                  </Button>
                </div>
              </div>
            )}
          </Card>
        )}
      </div>
    </div>
  );
}
