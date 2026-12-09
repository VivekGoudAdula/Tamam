import { CheckCircle2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Button, Input, Modal } from "../ui";
import { API_URL } from "../../lib/api";

interface LeadEnquiryModalProps {
  open: boolean;
  onClose: () => void;
  slug: string;
  hotelName: string;
  initialCheckIn?: string;
  initialCheckOut?: string;
  initialGuests?: number;
  initialMessage?: string;
}

/**
 * Public enquiry / lead capture modal for /h/:slug visitors.
 */
export function LeadEnquiryModal({
  open,
  onClose,
  slug,
  hotelName,
  initialCheckIn = "",
  initialCheckOut = "",
  initialGuests,
  initialMessage = "",
}: LeadEnquiryModalProps) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [checkIn, setCheckIn] = useState(initialCheckIn);
  const [checkOut, setCheckOut] = useState(initialCheckOut);
  const [guests, setGuests] = useState(initialGuests ? String(initialGuests) : "");
  const [message, setMessage] = useState(initialMessage);
  const [consent, setConsent] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);

  useEffect(() => {
    if (open) {
      setCheckIn(initialCheckIn);
      setCheckOut(initialCheckOut);
      setGuests(initialGuests ? String(initialGuests) : "");
      if (initialMessage) setMessage(initialMessage);
      setError(null);
      setSubmitted(false);
    }
  }, [open, initialCheckIn, initialCheckOut, initialGuests, initialMessage]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!consent) {
      setError("Please confirm consent so our team can respond to your enquiry.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch(`${API_URL}/public/hotels/${encodeURIComponent(slug)}/leads`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name.trim(),
          email: email.trim(),
          phone: phone.trim() || null,
          message: message.trim(),
          check_in: checkIn || null,
          check_out: checkOut || null,
          guests: guests ? Number(guests) : null,
          consent: true,
        }),
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || `Request failed (${res.status})`);
      }
      setSubmitted(true);
      setName("");
      setEmail("");
      setPhone("");
      setMessage("");
      setConsent(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to send enquiry");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Contact ${hotelName}`}
      subtitle="Share your preferred dates or questions. Our reservations team will reply directly."
    >
      {submitted ? (
        <div className="space-y-4 py-4 text-center">
          <CheckCircle2 className="mx-auto h-10 w-10 text-success" />
          <div className="font-display text-2xl font-semibold text-ivory">Enquiry received</div>
          <p className="text-xs text-slate-300">
            Thank you. The {hotelName} team has received your enquiry and will follow up shortly.
          </p>
          <Button onClick={onClose} className="w-full">
            Done
          </Button>
        </div>
      ) : (
        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3.5">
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
              label="Phone (optional)"
              tone="dark"
              type="tel"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              placeholder="+971 50 123 4567"
            />
          </div>

          <div className="grid grid-cols-3 gap-2">
            <Input
              label="Check-in"
              tone="dark"
              type="date"
              value={checkIn}
              onChange={(e) => setCheckIn(e.target.value)}
            />
            <Input
              label="Check-out"
              tone="dark"
              type="date"
              value={checkOut}
              onChange={(e) => setCheckOut(e.target.value)}
            />
            <Input
              label="Guests"
              tone="dark"
              type="number"
              min={1}
              max={20}
              value={guests}
              onChange={(e) => setGuests(e.target.value)}
              placeholder="2"
            />
          </div>

          <div className="space-y-1.5">
            <label className="block text-xs font-medium text-gold-300">Message</label>
            <textarea
              rows={3}
              required
              minLength={2}
              maxLength={1500}
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              placeholder="Tell us about your stay preferences, room type, or special requests..."
              className="w-full rounded-xl border border-gold-500/25 bg-navy-950 px-3.5 py-2.5 text-sm text-ivory placeholder-slate-500 focus:border-gold-500 focus:outline-none"
            />
          </div>

          <label className="flex cursor-pointer items-start gap-2.5 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={consent}
              onChange={(e) => setConsent(e.target.checked)}
              className="mt-0.5 h-4 w-4 accent-gold-500"
            />
            <span>I consent to {hotelName} storing my enquiry details to respond to this request.</span>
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
              {submitting ? "Sending..." : "Send enquiry"}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  );
}
