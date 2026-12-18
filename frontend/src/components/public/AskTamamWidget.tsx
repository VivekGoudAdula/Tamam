import { CheckCircle2, Clock, CreditCard, Mail, MessageSquare, Phone, Send, Sparkles, X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { API_URL } from "../../lib/api";
import { CallbackPhoneWidget } from "../CallbackPhoneWidget";

interface ProposalCard {
  type?: "room_proposal" | "table_proposal";
  card_id?: string;
  // Room proposal fields
  room_type: string;
  photo_id: string | null;
  check_in: string;
  check_out: string;
  check_in_display: string;
  check_out_display: string;
  nights: number;
  adults: number;
  children: number;
  currency: string;
  nightly_rate: number;
  subtotal: number;
  tax_lines: { name: string; percent: number; amount: number }[];
  per_night_fee: { name: string; total_amount: number } | null;
  total: number;
  policy_text: string;
  preferences: Record<string, boolean>;
  preference_results: Record<string, string>;
  // Table proposal fields
  restaurant_id?: string;
  restaurant_name?: string;
  cuisine?: string;
  date?: string;
  weekday?: string;
  time?: string;
  party_size?: number;
  confirmation_mode?: string;
}

interface SessionBookingState {
  id: string;
  code: string;
  status: "held" | "confirmed" | "cancelled" | "expired";
  payment_status?: string | null;
  room_type: string;
  check_in: string;
  check_out: string;
  nights: number;
  hold_expires_at: string | null;
  preference_results?: Record<string, string>;
  price_snapshot?: { currency?: string; total?: number };
}

interface ChatTurn {
  role: "visitor" | "assistant";
  content: string;
  cards?: ProposalCard[];
  showLeadForm?: boolean;
}

interface AskTamamWidgetProps {
  slug: string;
  hotelName: string;
  languages: string[];
  onOpenLeadForm: () => void;
}

const SUPPORTED_LANGS = ["en", "ar", "hi", "ru"] as const;
type ConciergeLang = (typeof SUPPORTED_LANGS)[number];

const LANG_LABELS: Record<ConciergeLang, string> = {
  en: "English",
  ar: "العربية",
  hi: "हिन्दी",
  ru: "Русский",
};

const SUGGESTED_QUESTIONS: Record<ConciergeLang, string[]> = {
  en: [
    "What time is breakfast?",
    "What room types do you have?",
    "Tell me about your restaurants",
    "Help me book a room",
  ],
  ar: [
    "ما هو وقت الإفطار؟",
    "ما هي أنواع الغرف المتوفرة؟",
    "أخبرني عن المطاعم",
    "ساعدني في حجز غرفة",
  ],
  hi: [
    "नाश्ते का समय क्या है?",
    "आपके पास कौन से रूम उपलब्ध हैं?",
    "रेस्तरां के बारे में बताएं",
    "कमरा बुक करने में मदद करें",
  ],
  ru: [
    "Во сколько подается завтрак?",
    "Какие типы номеров доступны?",
    "Расскажите о ресторанах",
    "Помогите забронировать номер",
  ],
};

function detectBrowserLanguage(allowed: string[]): ConciergeLang {
  const nav = (typeof navigator !== "undefined" ? navigator.language : "en").slice(0, 2).toLowerCase();
  if (SUPPORTED_LANGS.includes(nav as ConciergeLang) && (!allowed.length || allowed.includes(nav))) {
    return nav as ConciergeLang;
  }
  return "en";
}

function getOrCreateSessionId(slug: string): string {
  const key = `tamam_concierge_${slug}`;
  const existing = window.sessionStorage.getItem(key);
  if (existing) return existing;
  const created =
    typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : `pub-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  window.sessionStorage.setItem(key, created);
  return created;
}

function formatCountdown(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

/**
 * Floating "Ask Tamam" concierge widget with read-only booking proposals and inline hold/pay flow.
 */
export function AskTamamWidget({
  slug,
  hotelName,
  languages,
  voiceEnabled = false,
  onOpenLeadForm,
}: AskTamamWidgetProps & { voiceEnabled?: boolean }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [phonePanelOpen, setPhonePanelOpen] = useState(false);
  const [language, setLanguage] = useState<ConciergeLang>(() => detectBrowserLanguage(languages));
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [typing, setTyping] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  // Inline details form state
  const [activeProposal, setActiveProposal] = useState<ProposalCard | null>(null);
  const [activeTableProposal, setActiveTableProposal] = useState<ProposalCard | null>(null);
  const [tableNotes, setTableNotes] = useState("");
  const [tableBookedResult, setTableBookedResult] = useState<{
    code: string;
    status: string;
    restaurant_name: string;
    date: string;
    time: string;
    token?: string;
  } | null>(null);
  const [tableSubmitting, setTableSubmitting] = useState(false);
  const [tableError, setTableError] = useState<string | null>(null);
  const [guestName, setGuestName] = useState("");
  const [guestEmail, setGuestEmail] = useState("");
  const [guestPhone, setGuestPhone] = useState("");
  const [arrivalTime, setArrivalTime] = useState("");
  const [specialRequests, setSpecialRequests] = useState("");
  const [consent, setConsent] = useState(false);
  const [website, setWebsite] = useState("");
  const [submittingHold, setSubmittingHold] = useState(false);
  const [holdError, setHoldError] = useState<string | null>(null);

  // Active session hold state
  const [bookingToken, setBookingToken] = useState<string | null>(() =>
    window.sessionStorage.getItem(`tamam_concierge_tok_${slug}`),
  );
  const [sessionBooking, setSessionBooking] = useState<SessionBookingState | null>(null);
  const [emailLinkMsg, setEmailLinkMsg] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [turns, typing, open, activeProposal, sessionBooking]);

  useEffect(() => {
    if (!open || !sessionBooking) return;
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [open, sessionBooking]);

  useEffect(() => {
    if (!open) return;
    const sessionId = getOrCreateSessionId(slug);
    let active = true;
    const poll = async () => {
      try {
        const res = await fetch(
          `${API_URL}/public/hotels/${encodeURIComponent(slug)}/concierge/session/${encodeURIComponent(sessionId)}/booking`,
        );
        if (!res.ok || !active) return;
        const body = (await res.json()) as {
          found?: boolean;
          booking?: SessionBookingState | null;
          voice_cards?: ProposalCard[];
          callback_id?: string | null;
        };
        if (body.found && body.booking && body.booking.status !== "cancelled") {
          setSessionBooking(body.booking);
        } else {
          setSessionBooking(null);
          setBookingToken(null);
          window.sessionStorage.removeItem(`tamam_concierge_tok_${slug}`);
        }
        if (Array.isArray(body.voice_cards) && body.voice_cards.length > 0) {
          setTurns((prev) => {
            const existingKeys = new Set(
              prev.flatMap((t) =>
                (t.cards || []).map(
                  (c) =>
                    c.card_id ||
                    `${c.type}-${c.room_type}-${c.check_in}-${c.check_out}-${c.restaurant_id}-${c.date}-${c.time}`,
                ),
              ),
            );
            const fresh = body.voice_cards!.filter(
              (c) =>
                !existingKeys.has(
                  c.card_id ||
                    `${c.type}-${c.room_type}-${c.check_in}-${c.check_out}-${c.restaurant_id}-${c.date}-${c.time}`,
                ),
            );
            if (!fresh.length) return prev;
            return [
              ...prev,
              {
                role: "assistant",
                content: "From your phone call — tap a card below to continue:",
                cards: fresh,
              },
            ];
          });
        }
      } catch {
        // Ignore transient poll errors
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 3000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [open, slug]);

  async function sendMessage(text: string) {
    const trimmed = text.trim();
    if (!trimmed || typing) return;
    setError(null);
    setInput("");
    setTurns((prev) => [...prev, { role: "visitor", content: trimmed }]);
    setTyping(true);
    try {
      const sessionId = getOrCreateSessionId(slug);
      const res = await fetch(`${API_URL}/public/hotels/${encodeURIComponent(slug)}/concierge`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          message: trimmed.slice(0, 500),
          language,
        }),
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || `Unable to reach concierge (${res.status})`);
      }
      const data = (await res.json()) as {
        reply: string;
        cards?: ProposalCard[];
        show_lead_form?: boolean;
        budget_exhausted?: boolean;
      };
      setTurns((prev) => [
        ...prev,
        {
          role: "assistant",
          content: data.reply,
          cards: Array.isArray(data.cards) ? data.cards : [],
          showLeadForm: Boolean(data.show_lead_form || data.budget_exhausted),
        },
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to send message");
    } finally {
      setTyping(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void sendMessage(input);
  }

  async function submitHoldForm(e: FormEvent) {
    e.preventDefault();
    if (!activeProposal) return;
    if (!consent) {
      setHoldError("Please accept the cancellation policy.");
      return;
    }
    setSubmittingHold(true);
    setHoldError(null);
    try {
      const sessionId = getOrCreateSessionId(slug);
      const res = await fetch(`${API_URL}/public/hotels/${encodeURIComponent(slug)}/holds`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          room_type: activeProposal.room_type,
          check_in: activeProposal.check_in,
          check_out: activeProposal.check_out,
          adults: activeProposal.adults,
          children: activeProposal.children,
          name: guestName.trim(),
          email: guestEmail.trim(),
          phone: guestPhone.trim(),
          arrival_time: arrivalTime.trim() || null,
          special_requests: specialRequests.trim(),
          consent: true,
          website,
          language,
          source: "concierge",
          concierge_session_id: sessionId,
          preferences: activeProposal.preferences,
        }),
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || `Unable to hold room (${res.status})`);
      }
      const data = (await res.json()) as {
        booking: SessionBookingState;
        booking_token: string;
      };
      window.sessionStorage.setItem(`tamam_concierge_tok_${slug}`, data.booking_token);
      setBookingToken(data.booking_token);
      setSessionBooking(data.booking);
      setActiveProposal(null);
    } catch (err) {
      setHoldError(err instanceof Error ? err.message : "Unable to place hold");
    } finally {
      setSubmittingHold(false);
    }
  }

  async function submitTableForm(e: FormEvent) {
    e.preventDefault();
    if (!activeTableProposal || tableSubmitting) return;
    setTableSubmitting(true);
    setTableError(null);
    try {
      const sessionId = getOrCreateSessionId(slug);
      const res = await fetch(`${API_URL}/public/hotels/${encodeURIComponent(slug)}/table-bookings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          restaurant_id: activeTableProposal.restaurant_id,
          date: activeTableProposal.date,
          time: activeTableProposal.time,
          party_size: activeTableProposal.party_size || 2,
          name: guestName,
          email: guestEmail,
          phone: guestPhone,
          notes: tableNotes,
          consent,
          website,
          language,
          source: "concierge",
          concierge_session_id: sessionId,
        }),
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error((body as { detail?: string }).detail || "Unable to reserve table");
      }
      setTableBookedResult(body);
      setActiveTableProposal(null);
    } catch (err) {
      setTableError(err instanceof Error ? err.message : "Unable to reserve table");
    } finally {
      setTableSubmitting(false);
    }
  }

  async function handleEmailLink() {
    if (!bookingToken) return;
    setEmailLinkMsg(null);
    try {
      const res = await fetch(
        `${API_URL}/public/bookings/${encodeURIComponent(bookingToken)}/email-link`,
        { method: "POST" },
      );
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || "Unable to send email");
      }
      setEmailLinkMsg("Payment link emailed.");
    } catch (err) {
      setEmailLinkMsg(err instanceof Error ? err.message : "Unable to email link");
    }
  }

  const holdExpiresMs = sessionBooking?.hold_expires_at
    ? new Date(sessionBooking.hold_expires_at).getTime()
    : 0;
  const remainingMs = Math.max(0, holdExpiresMs - nowMs);
  const holdExpired =
    sessionBooking?.status === "expired" ||
    (sessionBooking?.status === "held" && holdExpiresMs > 0 && remainingMs === 0);

  return (
    <div className="fixed bottom-5 right-5 z-40">
      {open ? (
        <div
          role="dialog"
          aria-label="Ask Tamam AI assistant"
          className="flex h-[min(82vh,600px)] w-[min(calc(100vw-2rem),400px)] flex-col overflow-hidden rounded-2xl border border-gold-500/40 bg-navy-900 text-ivory shadow-royal-lg"
        >
          <div className="flex items-center justify-between gap-2 border-b border-gold-500/20 bg-navy-950 px-4 py-3">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-gold-300" />
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-display text-lg font-semibold text-ivory">Ask Tamam</span>
                  <span className="rounded-full border border-gold-500/40 bg-gold-500/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-gold-300">
                    AI assistant
                  </span>
                </div>
                <p className="text-[11px] text-slate-400">{hotelName}</p>
              </div>
            </div>
            <div className="flex items-center gap-1.5">
              <select
                aria-label="Reply language"
                value={language}
                onChange={(e) => setLanguage(e.target.value as ConciergeLang)}
                className="rounded-full border border-gold-500/30 bg-navy-900 px-2.5 py-1 text-[11px] text-ivory focus:border-gold-500 focus:outline-none"
              >
                {SUPPORTED_LANGS.map((code) => (
                  <option key={code} value={code}>
                    {LANG_LABELS[code]}
                  </option>
                ))}
              </select>
              <button
                type="button"
                aria-label="Close Ask Tamam"
                onClick={() => setOpen(false)}
                className="rounded-full p-1.5 text-slate-400 hover:bg-white/10 hover:text-ivory"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          <div ref={scrollRef} className="flex-1 space-y-3 overflow-y-auto p-4">
            {turns.length === 0 && (
              <div className="space-y-3">
                <p className="text-xs leading-relaxed text-slate-300">
                  Hello! I&apos;m Tamam, the AI assistant for {hotelName}. Ask about rooms, dining,
                  availability, or let me help prepare a room hold.
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {SUGGESTED_QUESTIONS[language].map((q) => (
                    <button
                      key={q}
                      type="button"
                      onClick={() => void sendMessage(q)}
                      className="rounded-full border border-gold-500/30 bg-navy-950/70 px-3 py-1.5 text-left text-[11px] text-gold-300 transition hover:border-gold-500 hover:bg-gold-500/10"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {turns.map((turn, idx) => (
              <div
                key={idx}
                className={`flex flex-col ${
                  turn.role === "visitor" ? "items-end" : "items-start"
                }`}
              >
                <div
                  dir="auto"
                  className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
                    turn.role === "visitor"
                      ? "bg-gold-500 font-medium text-navy-950"
                      : "border border-gold-500/20 bg-navy-950/90 text-ivory"
                  }`}
                >
                  {turn.content}
                </div>

                {turn.cards?.map((card, cIdx) =>
                  card.type === "table_proposal" ? (
                    <div
                      key={cIdx}
                      className="mt-2 w-full overflow-hidden rounded-xl border border-gold-500/35 bg-navy-950 p-3 text-xs"
                    >
                      <div className="font-display text-base font-semibold text-ivory">
                        {card.restaurant_name}
                      </div>
                      <div className="text-[11px] text-gold-300">
                        {card.weekday} {card.date} · {card.time} · {card.party_size} guests
                      </div>
                      <p className="mt-1 text-[11px] text-slate-300">{card.confirmation_mode}</p>
                      <button
                        type="button"
                        onClick={() => {
                          setActiveTableProposal(card);
                          setTableError(null);
                          setTableBookedResult(null);
                        }}
                        className="mt-2.5 w-full rounded-full bg-gold-500 py-2 text-xs font-semibold text-navy-950 transition hover:bg-gold-400"
                      >
                        Reserve
                      </button>
                    </div>
                  ) : (
                    <div
                      key={cIdx}
                      className="mt-2 w-full overflow-hidden rounded-xl border border-gold-500/35 bg-navy-950 text-xs"
                    >
                    {card.photo_id && (
                      <img
                        src={`${API_URL}/public/photos/${encodeURIComponent(card.photo_id)}?size=thumb`}
                        alt={card.room_type}
                        className="h-28 w-full object-cover"
                      />
                    )}
                    <div className="space-y-2 p-3">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="font-display text-base font-semibold text-ivory">
                            {card.room_type}
                          </div>
                          <div className="text-[11px] text-gold-300">
                            {card.check_in_display} to {card.check_out_display}, {card.nights}{" "}
                            {card.nights === 1 ? "night" : "nights"}
                          </div>
                        </div>
                        <span className="font-mono text-xs font-semibold text-gold-300">
                          {card.currency} {card.total.toLocaleString()}
                        </span>
                      </div>

                      <div className="space-y-0.5 border-t border-gold-500/15 pt-1.5 text-[11px] text-slate-300">
                        <div className="flex justify-between">
                          <span>Subtotal</span>
                          <span className="font-mono">
                            {card.currency} {card.subtotal.toLocaleString()}
                          </span>
                        </div>
                        {card.tax_lines.map((t) => (
                          <div key={t.name} className="flex justify-between text-slate-400">
                            <span>
                              {t.name} ({t.percent}%)
                            </span>
                            <span className="font-mono">
                              {card.currency} {t.amount.toLocaleString()}
                            </span>
                          </div>
                        ))}
                        {card.per_night_fee && (
                          <div className="flex justify-between text-slate-400">
                            <span>{card.per_night_fee.name}</span>
                            <span className="font-mono">
                              {card.currency} {card.per_night_fee.total_amount.toLocaleString()}
                            </span>
                          </div>
                        )}
                      </div>

                      {Object.keys(card.preference_results || {}).length > 0 && (
                        <div className="flex flex-wrap gap-1 pt-1">
                          {Object.entries(card.preference_results).map(([k, v]) => (
                            <span
                              key={k}
                              className={`rounded-full px-2 py-0.5 text-[10px] ${
                                v === "honored"
                                  ? "bg-emerald-500/15 text-emerald-300"
                                  : "bg-amber-500/15 text-amber-300"
                              }`}
                            >
                              {k.replace("_", " ")}: {v}
                            </span>
                          ))}
                        </div>
                      )}

                      <p className="text-[10px] text-slate-400">{card.policy_text}</p>

                      <button
                        type="button"
                        onClick={() => {
                          setActiveProposal(card);
                          setHoldError(null);
                        }}
                        className="w-full rounded-full bg-gold-500 py-2 text-xs font-semibold text-navy-950 transition hover:bg-gold-400"
                      >
                        Hold and pay
                      </button>
                    </div>
                  </div>
                  ),
                )}

                {turn.showLeadForm && (
                  <button
                    type="button"
                    onClick={onOpenLeadForm}
                    className="mt-1.5 rounded-full border border-gold-500 bg-gold-500/15 px-3 py-1 text-[11px] font-semibold text-gold-300 hover:bg-gold-500/25"
                  >
                    Contact the team / Open enquiry form
                  </button>
                )}
              </div>
            ))}

            {/* Inline Table Reservation Form (never sent to LLM) */}
            {activeTableProposal && (
              <form
                onSubmit={(e) => void submitTableForm(e)}
                className="space-y-2.5 rounded-xl border border-gold-500/45 bg-navy-950 p-3 text-xs"
              >
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-gold-300">
                    Reserve {activeTableProposal.restaurant_name} ({activeTableProposal.time})
                  </span>
                  <button
                    type="button"
                    onClick={() => setActiveTableProposal(null)}
                    className="text-slate-400 hover:text-ivory"
                  >
                    Cancel
                  </button>
                </div>
                <input
                  type="text"
                  required
                  minLength={2}
                  value={guestName}
                  onChange={(e) => setGuestName(e.target.value)}
                  placeholder="Full name *"
                  className="w-full rounded-lg border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
                />
                <input
                  type="email"
                  required
                  value={guestEmail}
                  onChange={(e) => setGuestEmail(e.target.value)}
                  placeholder="Email address *"
                  className="w-full rounded-lg border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
                />
                <input
                  type="tel"
                  required
                  minLength={5}
                  value={guestPhone}
                  onChange={(e) => setGuestPhone(e.target.value)}
                  placeholder="Phone number *"
                  className="w-full rounded-lg border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
                />
                <input
                  type="text"
                  value={tableNotes}
                  onChange={(e) => setTableNotes(e.target.value)}
                  placeholder="Allergies / occasion (optional)"
                  className="w-full rounded-lg border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
                />
                <label className="flex items-start gap-2 text-[11px] text-slate-300">
                  <input
                    type="checkbox"
                    required
                    checked={consent}
                    onChange={(e) => setConsent(e.target.checked)}
                    className="mt-0.5"
                  />
                  <span>I consent to share my contact details for this reservation.</span>
                </label>
                {tableError && <p className="text-[11px] text-red-300">{tableError}</p>}
                <button
                  type="submit"
                  disabled={tableSubmitting}
                  className="w-full rounded-full bg-gold-500 py-2 text-xs font-semibold text-navy-950"
                >
                  {tableSubmitting ? "Reserving..." : "Confirm reservation"}
                </button>
              </form>
            )}

            {tableBookedResult && (
              <div className="space-y-1.5 rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 text-xs text-emerald-200">
                <div className="font-semibold">
                  {tableBookedResult.status === "confirmed"
                    ? "Table confirmed!"
                    : "Request received — restaurant will confirm."}
                </div>
                <div>
                  {tableBookedResult.restaurant_name} · {tableBookedResult.date} at{" "}
                  {tableBookedResult.time} · Code: {tableBookedResult.code}
                </div>
                {tableBookedResult.token && (
                  <button
                    type="button"
                    onClick={() => navigate(`/t/${tableBookedResult.token}`)}
                    className="text-gold-300 underline"
                  >
                    Manage reservation
                  </button>
                )}
              </div>
            )}

            {/* Inline Guest Details Form (never sent to LLM) */}
            {activeProposal && (
              <form
                onSubmit={(e) => void submitHoldForm(e)}
                className="space-y-2.5 rounded-xl border border-gold-500/45 bg-navy-950 p-3 text-xs"
              >
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-gold-300">
                    Hold {activeProposal.room_type}
                  </span>
                  <button
                    type="button"
                    onClick={() => setActiveProposal(null)}
                    className="text-slate-400 hover:text-ivory"
                  >
                    Cancel
                  </button>
                </div>
                <input
                  type="text"
                  required
                  minLength={2}
                  value={guestName}
                  onChange={(e) => setGuestName(e.target.value)}
                  placeholder="Full name *"
                  className="w-full rounded-lg border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
                />
                <input
                  type="email"
                  required
                  value={guestEmail}
                  onChange={(e) => setGuestEmail(e.target.value)}
                  placeholder="Email *"
                  className="w-full rounded-lg border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
                />
                <input
                  type="tel"
                  required
                  minLength={5}
                  value={guestPhone}
                  onChange={(e) => setGuestPhone(e.target.value)}
                  placeholder="Phone *"
                  className="w-full rounded-lg border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
                />
                <input
                  type="text"
                  value={arrivalTime}
                  onChange={(e) => setArrivalTime(e.target.value)}
                  placeholder="Arrival time (optional)"
                  className="w-full rounded-lg border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
                />
                <input
                  type="text"
                  value={specialRequests}
                  onChange={(e) => setSpecialRequests(e.target.value)}
                  placeholder="Special requests (optional)"
                  className="w-full rounded-lg border border-gold-500/25 bg-navy-900 px-2.5 py-1.5 text-xs text-ivory"
                />
                <input
                  type="text"
                  tabIndex={-1}
                  autoComplete="off"
                  value={website}
                  onChange={(e) => setWebsite(e.target.value)}
                  className="hidden"
                />
                <label className="flex items-start gap-2 text-[11px] text-slate-300">
                  <input
                    type="checkbox"
                    checked={consent}
                    onChange={(e) => setConsent(e.target.checked)}
                    className="mt-0.5 h-3.5 w-3.5 accent-gold-500"
                  />
                  <span>I accept the cancellation policy and consent to hold this room.</span>
                </label>
                {holdError && <p className="text-[11px] text-rose-300">{holdError}</p>}
                <button
                  type="submit"
                  disabled={submittingHold}
                  className="w-full rounded-full bg-gold-500 py-2 text-xs font-semibold text-navy-950"
                >
                  {submittingHold ? "Holding room..." : "Confirm hold & continue to pay"}
                </button>
              </form>
            )}

            {/* Live Session Hold / Payment Status Card */}
            {sessionBooking && sessionBooking.status !== "cancelled" && (
              <div className="space-y-2 rounded-xl border border-gold-500/45 bg-navy-950 p-3 text-xs">
                {sessionBooking.status === "confirmed" ? (
                  <div className="flex items-start gap-2 text-emerald-300">
                    <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                    <div>
                      <div className="font-semibold">
                        Payment received, booking confirmed — check your email
                      </div>
                      <div className="text-[11px] text-slate-300">
                        Code: {sessionBooking.code} · {sessionBooking.room_type}
                      </div>
                    </div>
                  </div>
                ) : holdExpired ? (
                  <div className="space-y-2">
                    <div className="font-semibold text-amber-300">Your hold ended</div>
                    <button
                      type="button"
                      onClick={() => {
                        setSessionBooking(null);
                        setBookingToken(null);
                        window.sessionStorage.removeItem(`tamam_concierge_tok_${slug}`);
                      }}
                      className="rounded-full border border-gold-500 px-3 py-1 text-[11px] text-gold-300"
                    >
                      Search again
                    </button>
                  </div>
                ) : (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="inline-flex items-center gap-1.5 font-semibold text-ivory">
                        <Clock className="h-3.5 w-3.5 text-gold-300" />
                        Hold {sessionBooking.code}
                      </span>
                      <span className="font-mono font-bold text-gold-300">
                        {formatCountdown(remainingMs)}
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {bookingToken && (
                        <>
                          <button
                            type="button"
                            onClick={() =>
                              navigate(`/bookings/${encodeURIComponent(bookingToken)}`)
                            }
                            className="inline-flex items-center gap-1 rounded-full bg-gold-500 px-3 py-1.5 text-[11px] font-semibold text-navy-950"
                          >
                            <CreditCard className="h-3 w-3" />
                            <span>Pay now</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleEmailLink()}
                            className="inline-flex items-center gap-1 rounded-full border border-gold-500/40 px-3 py-1.5 text-[11px] text-gold-300"
                          >
                            <Mail className="h-3 w-3" />
                            <span>Email me this link</span>
                          </button>
                        </>
                      )}
                    </div>
                    {emailLinkMsg && (
                      <div className="text-[11px] text-emerald-300">{emailLinkMsg}</div>
                    )}
                  </div>
                )}
              </div>
            )}

            {typing && (
              <div className="flex items-center gap-1.5 text-xs text-gold-300">
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-gold-300" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-gold-300 [animation-delay:120ms]" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-gold-300 [animation-delay:240ms]" />
                <span className="ml-1 text-[11px] text-slate-400">Tamam is typing...</span>
              </div>
            )}

            {error && (
              <p className="rounded-xl border border-danger/40 bg-danger/15 px-3 py-2 text-[11px] text-rose-200">
                {error}
              </p>
            )}
          </div>

          <div className="border-t border-gold-500/20 bg-navy-950 p-3">
            {phonePanelOpen && (
              <div className="mb-3">
                <CallbackPhoneWidget
                  mode="public"
                  slug={slug}
                  sessionId={getOrCreateSessionId(slug)}
                  onClose={() => setPhonePanelOpen(false)}
                  onCardsReceived={(cards) => {
                    const typed = cards as unknown as ProposalCard[];
                    setTurns((prev) => {
                      const existingKeys = new Set(
                        prev.flatMap((t) =>
                          (t.cards || []).map(
                            (c) => c.card_id || `${c.type}-${c.room_type}-${c.check_in}-${c.check_out}-${c.restaurant_id}-${c.date}-${c.time}`,
                          ),
                        ),
                      );
                      const fresh = typed.filter(
                        (c) =>
                          !existingKeys.has(
                            c.card_id || `${c.type}-${c.room_type}-${c.check_in}-${c.check_out}-${c.restaurant_id}-${c.date}-${c.time}`,
                          ),
                      );
                      if (!fresh.length) return prev;
                      return [
                        ...prev,
                        {
                          role: "assistant",
                          content: "From your phone call — tap a card below to continue:",
                          cards: fresh,
                        },
                      ];
                    });
                  }}
                />
              </div>
            )}
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="text-[10px] text-slate-400">Read-only AI · Max 500 chars</span>
              <div className="flex items-center gap-3">
                {voiceEnabled && (
                  <button
                    type="button"
                    onClick={() => setPhonePanelOpen((v) => !v)}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-gold-300 hover:underline"
                  >
                    <Phone className="h-3 w-3" /> Talk to Tamam by phone
                  </button>
                )}
                <button
                  type="button"
                  onClick={onOpenLeadForm}
                  className="text-[11px] font-medium text-gold-300 hover:underline"
                >
                  Contact the team
                </button>
              </div>
            </div>
            <form onSubmit={handleSubmit} className="flex items-center gap-2">
              <input
                type="text"
                maxLength={500}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Ask a question..."
                className="min-w-0 flex-1 rounded-full border border-gold-500/25 bg-navy-900 px-3.5 py-2 text-xs text-ivory placeholder-slate-500 focus:border-gold-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={typing || !input.trim()}
                aria-label="Send message"
                className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gold-500 text-navy-950 disabled:opacity-40"
              >
                <Send className="h-3.5 w-3.5" />
              </button>
            </form>
          </div>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="btn-gold-hover-outline inline-flex items-center gap-2 rounded-full border border-gold-500 bg-gold-500 px-5 py-3 text-sm font-semibold text-navy-950 shadow-royal-lg"
        >
          <MessageSquare className="h-4 w-4" />
          <span>Ask Tamam</span>
        </button>
      )}
    </div>
  );
}
