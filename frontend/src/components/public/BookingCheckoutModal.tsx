import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { Button, Input, Modal } from "../ui";
import { API_URL } from "../../lib/api";
import { formatStayRange } from "../../lib/dates";

export interface AvailableRoomOption {
  name: string;
  currency: string;
  nightly_rate: number;
  nights: number;
  subtotal: number;
  tax_lines: { name: string; percent: number; amount: number }[];
  per_night_fee: { name: string; amount_per_night: number; total_amount: number } | null;
  total: number;
}

interface BookingCheckoutModalProps {
  open: boolean;
  onClose: () => void;
  slug: string;
  hotelName: string;
  room: AvailableRoomOption | null;
  checkIn: string;
  checkOut: string;
  adults: number;
  children: number;
  policyText: string;
  holdMinutes: number;
}

/**
 * Checkout modal for placing a 15-minute hold on an available room type.
 */
export function BookingCheckoutModal({
  open,
  onClose,
  slug,
  hotelName,
  room,
  checkIn,
  checkOut,
  adults,
  children,
  policyText,
  holdMinutes,
}: BookingCheckoutModalProps) {
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [arrivalTime, setArrivalTime] = useState("");
  const [specialRequests, setSpecialRequests] = useState("");
  const [consent, setConsent] = useState(false);
  const [website, setWebsite] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!room) return null;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!room) return;
    if (!consent) {
      setError("Please accept the cancellation policy and consent to proceed.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch(`${API_URL}/public/hotels/${encodeURIComponent(slug)}/holds`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          room_type: room.name,
          check_in: checkIn,
          check_out: checkOut,
          adults,
          children,
          name: name.trim(),
          email: email.trim(),
          phone: phone.trim(),
          arrival_time: arrivalTime.trim() || null,
          special_requests: specialRequests.trim(),
          consent: true,
          website,
          language: (["en", "ar", "hi", "ru"].includes(navigator.language.slice(0, 2))
            ? navigator.language.slice(0, 2)
            : "en"),
        }),
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || `Hold failed (${res.status})`);
      }
      const data = (await res.json()) as { booking_token: string };
      onClose();
      navigate(`/bookings/${encodeURIComponent(data.booking_token)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to place hold");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Hold ${room.name}`}
      subtitle={`${hotelName} · ${formatStayRange(checkIn, checkOut, room.nights)}`}
    >
      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3.5">
        <div className="rounded-xl border border-gold-500/25 bg-navy-950/70 p-3 text-xs space-y-1">
          <div className="flex justify-between text-slate-300">
            <span>
              {room.currency} {room.nightly_rate.toLocaleString()} × {room.nights} nights
            </span>
            <span className="font-mono">
              {room.currency} {room.subtotal.toLocaleString()}
            </span>
          </div>
          {room.tax_lines.map((t) => (
            <div key={t.name} className="flex justify-between text-slate-400">
              <span>
                {t.name} ({t.percent}%)
              </span>
              <span className="font-mono">
                {room.currency} {t.amount.toLocaleString()}
              </span>
            </div>
          ))}
          {room.per_night_fee && (
            <div className="flex justify-between text-slate-400">
              <span>{room.per_night_fee.name}</span>
              <span className="font-mono">
                {room.currency} {room.per_night_fee.total_amount.toLocaleString()}
              </span>
            </div>
          )}
          <div className="flex justify-between border-t border-gold-500/20 pt-1.5 font-semibold text-ivory">
            <span>Total</span>
            <span className="font-mono text-gold-300">
              {room.currency} {room.total.toLocaleString()}
            </span>
          </div>
        </div>

        <p className="rounded-xl border border-gold-500/20 bg-navy-950/50 px-3 py-2 text-[11px] text-slate-300">
          {policyText}
        </p>

        {/* Honeypot field */}
        <input
          type="text"
          tabIndex={-1}
          autoComplete="off"
          value={website}
          onChange={(e) => setWebsite(e.target.value)}
          className="hidden"
          aria-hidden="true"
        />

        <Input
          label="Full name"
          tone="dark"
          required
          minLength={2}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Layla Al Mansoori"
        />
        <div className="grid gap-3 sm:grid-cols-2">
          <Input
            label="Email"
            tone="dark"
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="layla@example.com"
          />
          <Input
            label="Phone"
            tone="dark"
            type="tel"
            required
            minLength={5}
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            placeholder="+971 50 123 4567"
          />
        </div>
        <Input
          label="Estimated arrival time (optional)"
          tone="dark"
          value={arrivalTime}
          onChange={(e) => setArrivalTime(e.target.value)}
          placeholder="16:00"
        />
        <div className="space-y-1">
          <label className="block text-xs font-medium text-gold-300">
            Special requests (optional — never enter card numbers)
          </label>
          <textarea
            rows={2}
            maxLength={1000}
            value={specialRequests}
            onChange={(e) => setSpecialRequests(e.target.value)}
            placeholder="High floor, late arrival..."
            className="w-full rounded-xl border border-gold-500/25 bg-navy-950 px-3.5 py-2 text-xs text-ivory placeholder-slate-500 focus:border-gold-500 focus:outline-none"
          />
        </div>

        <label className="flex cursor-pointer items-start gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={consent}
            onChange={(e) => setConsent(e.target.checked)}
            className="mt-0.5 h-4 w-4 accent-gold-500"
          />
          <span>
            I agree to hold this room for {holdMinutes} minutes and accept the cancellation policy.
          </span>
        </label>

        {error && (
          <p className="rounded-xl border border-danger/40 bg-danger/15 px-3 py-2 text-xs text-rose-200">
            {error}
          </p>
        )}

        <div className="flex justify-end gap-2 pt-1">
          <Button type="button" variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={submitting}>
            {submitting ? "Holding room..." : `Hold room (${holdMinutes} min)`}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
