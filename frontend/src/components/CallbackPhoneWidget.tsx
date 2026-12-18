import { Phone, PhoneOff, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Badge, Button, Input } from "./ui";
import { apiRequest, ApiError } from "../lib/api";

interface CallbackState {
  id: string;
  status: "queued" | "calling" | "in_call" | "completed" | "no_answer" | "failed" | "cancelled" | "blocked";
  phone_masked: string;
  language: string;
  topic: string;
  cards: Record<string, unknown>[];
  tasks_created: { id: string; title: string }[];
  summary: string;
  error_reason: string | null;
}

interface CallbackPhoneWidgetProps {
  mode: "public" | "guest";
  slug?: string;
  sessionId?: string;
  bookingPhoneMasked?: string | null;
  onClose: () => void;
  onCardsReceived?: (cards: Record<string, unknown>[]) => void;
}

const COUNTRY_CODES = [
  { code: "+971", label: "UAE (+971)" },
  { code: "+91", label: "India (+91)" },
  { code: "+1", label: "USA/Canada (+1)" },
  { code: "+44", label: "UK (+44)" },
  { code: "+966", label: "Saudi Arabia (+966)" },
];

const DISCLOSURE_TEXT =
  "An AI assistant will call this number. The call may be transcribed. You can say stop at any time.";

/**
 * Outbound callback request & live 3s status tracker for Public Hotel Page & Guest Stay App.
 */
export function CallbackPhoneWidget({
  mode,
  slug,
  sessionId,
  bookingPhoneMasked,
  onClose,
  onCardsReceived,
}: CallbackPhoneWidgetProps) {
  const [useBookingPhone, setUseBookingPhone] = useState(Boolean(mode === "guest" && bookingPhoneMasked));
  const [countryCode, setCountryCode] = useState("+971");
  const [localPhone, setLocalPhone] = useState("");
  const [language, setLanguage] = useState<"en" | "hi">("en");
  const [topic, setTopic] = useState(mode === "public" ? "booking" : "room request");
  const [firstName, setFirstName] = useState("");
  const [consent, setConsent] = useState(false);
  const [honeypot, setHoneypot] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeCb, setActiveCb] = useState<CallbackState | null>(null);
  const seenCardCountRef = useRef(0);

  const createPath =
    mode === "public" ? `/public/hotels/${slug}/callbacks` : "/guest/callbacks";
  const statusPath = (id: string) =>
    mode === "public" ? `/public/hotels/${slug}/callbacks/${id}` : `/guest/callbacks/${id}`;
  const cancelPath = (id: string) =>
    mode === "public" ? `/public/hotels/${slug}/callbacks/${id}/cancel` : `/guest/callbacks/${id}/cancel`;

  useEffect(() => {
    if (!activeCb || !["queued", "calling", "in_call"].includes(activeCb.status)) return;
    const timer = window.setInterval(async () => {
      try {
        const next = await apiRequest<CallbackState>(statusPath(activeCb.id));
        setActiveCb(next);
        const cards = next.cards || [];
        if (cards.length > seenCardCountRef.current && onCardsReceived) {
          const freshCards = cards.slice(seenCardCountRef.current);
          seenCardCountRef.current = cards.length;
          onCardsReceived(freshCards);
        }
      } catch {
        // Ignore transient poll errors.
      }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [activeCb, onCardsReceived]);

  async function handleStartCall() {
    setError(null);
    if (!consent) {
      setError("Please check the consent box to receive an AI phone call.");
      return;
    }
    const cleanLocal = localPhone.replace(/\D/g, "");
    const e164 = localPhone.trim().startsWith("+") ? localPhone.trim() : `${countryCode}${cleanLocal}`;
    if (!useBookingPhone && cleanLocal.length < 7) {
      setError("Please enter a valid phone number.");
      return;
    }
    setSubmitting(true);
    try {
      const body =
        mode === "public"
          ? {
              session_id: sessionId || `web-${Date.now()}`,
              phone: e164,
              language,
              topic,
              first_name: firstName.trim() || "Guest",
              consent,
              bot_check: "human",
              website: honeypot,
            }
          : {
              use_booking_phone: useBookingPhone,
              phone: useBookingPhone ? undefined : e164,
              language,
              topic,
              consent,
              website: honeypot,
            };
      const res = await apiRequest<CallbackState>(createPath, {
        method: "POST",
        body: JSON.stringify(body),
      });
      setActiveCb(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not place callback call.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCancel() {
    if (!activeCb) return;
    try {
      const res = await apiRequest<CallbackState>(cancelPath(activeCb.id), { method: "POST" });
      setActiveCb(res);
    } catch {
      // Ignore
    }
  }

  return (
    <div className="rounded-2xl border border-gold-500/45 bg-navy-950 p-4 text-ivory shadow-lg">
      <div className="flex items-center justify-between gap-2 border-b border-gold-500/20 pb-2.5">
        <div className="flex items-center gap-2">
          <Phone className="h-4 w-4 text-gold-400" />
          <span className="font-display text-base font-semibold">Talk to Tamam by phone</span>
        </div>
        <button type="button" onClick={onClose} aria-label="Close" className="text-slate-300 hover:text-white">
          <X className="h-4 w-4" />
        </button>
      </div>

      {!activeCb ? (
        <div className="mt-3 space-y-3 text-xs">
          {mode === "guest" && bookingPhoneMasked && (
            <label className="flex items-center gap-2 rounded-xl border border-gold-500/30 bg-navy-900/60 px-3 py-2">
              <input
                type="checkbox"
                checked={useBookingPhone}
                onChange={(e) => setUseBookingPhone(e.target.checked)}
              />
              <span>Call the number on my booking ({bookingPhoneMasked})</span>
            </label>
          )}

          {!useBookingPhone && (
            <div className="grid grid-cols-3 gap-2">
              <select
                value={countryCode}
                onChange={(e) => setCountryCode(e.target.value)}
                className="rounded-xl border border-gold-500/30 bg-navy-900 px-2 py-2 text-xs text-ivory"
              >
                {COUNTRY_CODES.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.label}
                  </option>
                ))}
              </select>
              <div className="col-span-2">
                <Input
                  value={localPhone}
                  onChange={(e) => setLocalPhone(e.target.value)}
                  placeholder="501234567"
                />
              </div>
            </div>
          )}

          {mode === "public" && (
            <Input
              label="First name"
              value={firstName}
              onChange={(e) => setFirstName(e.target.value)}
              placeholder="Your first name"
            />
          )}

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="mb-1 block text-[11px] text-slate-300">Language</label>
              <select
                value={language}
                onChange={(e) => setLanguage(e.target.value as "en" | "hi")}
                className="w-full rounded-xl border border-gold-500/30 bg-navy-900 px-2.5 py-2 text-xs text-ivory"
              >
                <option value="en">English</option>
                <option value="hi">Hindi (हिन्दी)</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-300">Topic</label>
              <select
                value={topic}
                onChange={(e) => setTopic(e.target.value)}
                className="w-full rounded-xl border border-gold-500/30 bg-navy-900 px-2.5 py-2 text-xs text-ivory"
              >
                <option value="booking">Booking</option>
                <option value="room request">Room request</option>
                <option value="question">Question</option>
              </select>
            </div>
          </div>

          <input
            type="text"
            tabIndex={-1}
            autoComplete="off"
            value={honeypot}
            onChange={(e) => setHoneypot(e.target.value)}
            className="hidden"
            aria-hidden="true"
          />

          <label className="flex items-start gap-2 text-[11px] leading-relaxed text-slate-300">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={consent}
              onChange={(e) => setConsent(e.target.checked)}
            />
            <span>{DISCLOSURE_TEXT}</span>
          </label>

          {error && <p className="text-[11px] text-red-300">{error}</p>}

          <Button
            type="button"
            className="min-h-[44px] w-full"
            disabled={submitting}
            onClick={() => void handleStartCall()}
          >
            {submitting ? "Connecting..." : "Call me now"}
          </Button>
        </div>
      ) : (
        <div className="mt-3 space-y-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-mono text-slate-300">{activeCb.phone_masked}</span>
            <Badge
              tone={
                activeCb.status === "completed"
                  ? "success"
                  : activeCb.status === "failed" || activeCb.status === "no_answer"
                    ? "danger"
                    : "gold"
              }
            >
              {activeCb.status.replace("_", " ")}
            </Badge>
          </div>

          {(activeCb.status === "queued" || activeCb.status === "calling") && (
            <div className="space-y-2">
              <p className="text-slate-200">Calling you now... Please answer your phone.</p>
              <Button size="sm" variant="secondary" className="w-full" onClick={() => void handleCancel()}>
                <PhoneOff className="mr-1.5 h-3.5 w-3.5" /> Cancel call
              </Button>
            </div>
          )}

          {activeCb.status === "in_call" && (
            <p className="text-gold-300">
              On the call — any room or table cards proposed will appear right on your screen.
            </p>
          )}

          {activeCb.status === "completed" && (
            <div className="space-y-1.5">
              <p className="font-semibold text-emerald-300">Call ended</p>
              {activeCb.summary && <p className="text-slate-200">{activeCb.summary}</p>}
              {activeCb.tasks_created.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {activeCb.tasks_created.map((t) => (
                    <Badge key={t.id} tone="success">
                      {t.title}
                    </Badge>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeCb.status === "no_answer" && (
            <p className="text-amber-300">
              No answer. You can try again after 10 minutes or continue in chat below.
            </p>
          )}

          {(activeCb.status === "failed" || activeCb.status === "cancelled") && (
            <p className="text-red-300">
              {activeCb.error_reason || "Call ended without connecting. You can continue in chat."}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
