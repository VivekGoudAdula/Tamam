import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ClipboardList,
  Globe,
  LogOut,
  Phone,
  Send,
  Sparkles,
  WifiOff,
  XCircle,
} from "lucide-react";
import { Badge, Button, Card, EmptyState, Skeleton, Toast } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { ApiError, apiRequest } from "../lib/api";
import type { TaskItem } from "../types/tasks";

interface ChatTaskChip {
  id: string;
  title: string;
}

interface TableProposalCard {
  card_id?: string;
  type: "table_proposal";
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  date: string;
  weekday: string;
  time: string;
  party_size: number;
  seats_left: number;
  approval_needed: boolean;
  confirmation_mode: string;
  cancel_cutoff_hours: number;
}

interface CheckoutProposalCard {
  type: "checkout_proposal";
  room_number: string;
  check_out_time: string;
  status: string;
  balance: {
    currency: string;
    total_amount: number;
    amount_paid: number;
    balance_remaining: number;
  };
}

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  tasks_created: ChatTaskChip[];
  table_cards?: TableProposalCard[];
  checkout_cards?: CheckoutProposalCard[];
  channel?: string;
  created_at: string;
}

interface ChatPostResponse {
  reply: string;
  tasks_created: TaskItem[];
  table_cards?: TableProposalCard[];
  checkout_cards?: CheckoutProposalCard[];
}

type ReplyLanguage = "en" | "ar" | "hi" | "ru";
type GuestTab = "chat" | "requests";

const LANGUAGE_OPTIONS: { code: ReplyLanguage; label: string }[] = [
  { code: "en", label: "English" },
  { code: "ar", label: "العربية" },
  { code: "hi", label: "हिन्दी" },
  { code: "ru", label: "Русский" },
];

const SUGGESTED_REQUESTS: Record<ReplyLanguage, string[]> = {
  en: [
    "Please send two extra bath towels to my room",
    "The AC feels warm — could engineering check it?",
    "Book a table for two at the restaurant at 8:00 PM",
  ],
  ar: [
    "يرجى إرسال منشفتي حمام إضافيتين إلى غرفتي",
    "التكييف دافئ، هل يمكن لفريق الصيانة فحصه؟",
    "احجز طاولة لشخصين في المطعم الساعة 8:00 مساءً",
  ],
  hi: [
    "कृपया मेरे कमरे में दो अतिरिक्त तौलिए भेजें",
    "एसी ठीक से ठंडा नहीं कर रहा, क्या इंजीनियरिंग जांच कर सकती है?",
    "आज रात 8:00 बजे रेस्तरां में दो लोगों के लिए टेबल बुक करें",
  ],
  ru: [
    "Принесите, пожалуйста, два дополнительных полотенца в номер",
    "Кондиционер слабо охлаждает — можно проверить?",
    "Забронируйте столик на двоих в ресторане на 20:00",
  ],
};

const TIMELINE_STEPS = ["Received", "Assigned", "In progress", "Done", "Confirmed"] as const;

function getTimelineStepIndex(task: TaskItem): number {
  if (task.verification === "confirmed") {
    return 4;
  }
  if (task.status === "completed") {
    return 3;
  }
  if (task.status === "acknowledged") {
    return 2;
  }
  if (task.status === "assigned") {
    return 1;
  }
  return 0;
}

/**
 * Mobile-first Guest concierge portal with Tamam AI chat and live request timeline.
 */
export function GuestPage() {
  const { user, logout } = useAuth();
  const [activeTab, setActiveTab] = useState<GuestTab>("chat");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [replyLanguage, setReplyLanguage] = useState<ReplyLanguage>("en");
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [loadingInitial, setLoadingInitial] = useState(true);
  const [chatError, setChatError] = useState<string | null>(null);
  const [requests, setRequests] = useState<TaskItem[]>([]);
  const [busyTaskId, setBusyTaskId] = useState<string | null>(null);
  const [reservingCardId, setReservingCardId] = useState<string | null>(null);
  const [reservedCardIds, setReservedCardIds] = useState<Record<string, string>>({});
  const [checkingOut, setCheckingOut] = useState(false);
  const [checkoutDone, setCheckoutDone] = useState<{
    room_number: string;
    balance: { currency: string; amount_paid: number; balance_remaining: number };
    feedback_token?: string | null;
  } | null>(null);
  const [stayInfo, setStayInfo] = useState<{
    stay_status: string;
    booking_code: string;
    check_in: string;
    check_out: string;
    check_in_time: string;
    check_out_time: string;
    hotel_name: string;
    hotel_phone?: string;
  } | null>(null);
  const [isOffline, setIsOffline] = useState(() =>
    typeof navigator !== "undefined" ? !navigator.onLine : false,
  );
  const chatEndRef = useRef<HTMLDivElement | null>(null);

  const isRtl = replyLanguage === "ar";
  const roomNumber = useMemo(
    () => user?.room ?? requests.find((item) => item.room)?.room ?? null,
    [user?.room, requests],
  );
  const pendingConfirmations = useMemo(
    () => requests.filter((item) => item.verification === "pending").length,
    [requests],
  );

  const loadChat = useCallback(async () => {
    try {
      const data = await apiRequest<ChatMessage[]>("/guest/chat");
      setMessages(data);
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, []);

  useEffect(() => {
    const onOnline = () => setIsOffline(false);
    const onOffline = () => setIsOffline(true);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, []);

  const loadRequests = useCallback(async () => {
    try {
      const data = await apiRequest<TaskItem[]>("/guest/requests");
      setRequests(data);
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, []);

  const loadLanguage = useCallback(async () => {
    try {
      const data = await apiRequest<{ reply_language: ReplyLanguage }>("/guest/language");
      setReplyLanguage(data.reply_language);
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, []);

  useEffect(() => {
    let active = true;
    void Promise.all([
      loadLanguage(),
      loadChat(),
      loadRequests(),
      apiRequest<typeof stayInfo>("/guest/stay-info")
        .then((info) => {
          if (active && info) setStayInfo(info);
        })
        .catch(() => {}),
    ]).finally(() => {
      if (active) {
        setLoadingInitial(false);
      }
    });

    const timer = window.setInterval(() => {
      void loadChat();
      void loadRequests();
    }, 5000);

    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [loadLanguage, loadChat, loadRequests]);

  async function handleLanguageChange(nextLanguage: ReplyLanguage) {
    setReplyLanguage(nextLanguage);
    setChatError(null);
    try {
      await apiRequest<{ reply_language: ReplyLanguage }>("/guest/language", {
        method: "PATCH",
        body: JSON.stringify({ reply_language: nextLanguage }),
      });
    } catch (err) {
      setChatError(err instanceof ApiError ? err.message : "Failed to save language");
    }
  }

  async function handleVerification(taskId: string, action: "confirm" | "report-issue") {
    setBusyTaskId(taskId);
    setChatError(null);
    try {
      await apiRequest(`/guest/requests/${taskId}/${action}`, {
        method: "POST",
        body: action === "report-issue" ? JSON.stringify({}) : undefined,
      });
      await loadChat();
      await loadRequests();
    } catch (err) {
      setChatError(err instanceof ApiError ? err.message : "Failed to update request status");
    } finally {
      setBusyTaskId(null);
    }
  }

  useEffect(() => {
    if (activeTab === "chat") {
      chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, sending, activeTab]);

  async function sendMessageText(rawText: string) {
    const text = rawText.trim();
    if (!text || sending) {
      return;
    }

    const optimisticUser: ChatMessage = {
      id: `temp-${Date.now()}`,
      role: "user",
      content: text,
      tasks_created: [],
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, optimisticUser]);
    setInput("");
    setSending(true);
    setChatError(null);

    try {
      const res = await apiRequest<ChatPostResponse>("/guest/chat", {
        method: "POST",
        body: JSON.stringify({ message: text }),
      });
      const assistantMsg: ChatMessage = {
        id: `reply-${Date.now()}`,
        role: "assistant",
        content: res.reply,
        tasks_created: res.tasks_created.map((t) => ({ id: t.id, title: t.title })),
        table_cards: res.table_cards || [],
        checkout_cards: res.checkout_cards || [],
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, assistantMsg]);
      await loadRequests();
    } catch (err) {
      setChatError(err instanceof ApiError ? err.message : "Failed to send message");
    } finally {
      setSending(false);
    }
  }

  async function handleSend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await sendMessageText(input);
  }

  async function handleReserveTableCard(card: TableProposalCard) {
    const cid = card.card_id || `${card.restaurant_id}-${card.date}-${card.time}`;
    if (reservingCardId || reservedCardIds[cid]) return;
    setReservingCardId(cid);
    setChatError(null);
    try {
      const booked = await apiRequest<{ code: string; status: string }>("/guest/table-bookings", {
        method: "POST",
        body: JSON.stringify({
          restaurant_id: card.restaurant_id,
          date: card.date,
          time: card.time,
          party_size: card.party_size,
          notes: "",
        }),
      });
      setReservedCardIds((prev) => ({ ...prev, [cid]: `${booked.code} (${booked.status})` }));
      await loadChat();
    } catch (err) {
      setChatError(err instanceof ApiError ? err.message : "Could not reserve table");
    } finally {
      setReservingCardId(null);
    }
  }

  async function handleGuestCheckout() {
    if (checkingOut) return;
    setCheckingOut(true);
    setChatError(null);
    try {
      const res = await apiRequest<{
        room_number: string;
        balance: { currency: string; amount_paid: number; balance_remaining: number };
        feedback_token?: string | null;
      }>("/guest/checkout", { method: "POST" });
      setCheckoutDone(res);
      setStayInfo((prev) => (prev ? { ...prev, stay_status: "checked_out" } : prev));
      await loadChat();
    } catch (err) {
      setChatError(err instanceof ApiError ? err.message : "Could not complete check-out");
    } finally {
      setCheckingOut(false);
    }
  }

  return (
    <div className="min-h-[100dvh] bg-sand/70 text-ink">
      <div className="mx-auto flex min-h-[100dvh] w-full max-w-[430px] flex-col bg-ivory shadow-royal-lg sm:border-x sm:border-line">
        {/* Sticky Mobile Header */}
        <header className="sticky top-0 z-30 border-b border-gold-500/30 bg-navy-950 px-4 pb-3 pt-[calc(0.75rem+env(safe-area-inset-top))] text-ivory">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="font-display text-lg font-semibold tracking-wide text-gold-300">
                  {stayInfo?.hotel_name || "Al Noor Grand Dubai"}
                </span>
              </div>
              <p className="mt-0.5 truncate text-xs text-ivory/80">
                {user?.name ?? "Guest"} ·{" "}
                {stayInfo?.stay_status === "upcoming"
                  ? `Pre-arrival (${stayInfo.check_in} ${stayInfo.check_in_time})`
                  : roomNumber
                    ? `Room ${roomNumber}`
                    : "Guest Suite"}
              </p>
            </div>

            <div className="flex items-center gap-1.5">
              {stayInfo?.hotel_phone && (
                <a
                  href={`tel:${stayInfo.hotel_phone}`}
                  aria-label="Call front desk"
                  className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1 rounded-xl border border-gold-500/35 bg-navy-900 px-2.5 text-xs font-medium text-gold-300 transition hover:bg-navy-800"
                >
                  <Phone className="h-4 w-4" />
                  <span className="hidden sm:inline">Front desk</span>
                </a>
              )}
              {stayInfo && stayInfo.stay_status !== "upcoming" && (
                <button
                  type="button"
                  disabled={sending}
                  onClick={() => {
                    setActiveTab("chat");
                    void sendMessageText("Emergency! Please send urgent help to my room immediately.");
                  }}
                  aria-label="Emergency"
                  className="inline-flex min-h-[44px] items-center justify-center gap-1 rounded-xl bg-danger px-2.5 text-xs font-semibold text-white transition hover:opacity-95 disabled:opacity-50"
                >
                  <AlertTriangle className="h-4 w-4" />
                  <span>Emergency</span>
                </button>
              )}
              {stayInfo && stayInfo.stay_status !== "upcoming" && stayInfo.stay_status !== "checked_out" && (
                <button
                  type="button"
                  disabled={checkingOut}
                  onClick={() => void handleGuestCheckout()}
                  className="inline-flex min-h-[44px] items-center justify-center rounded-xl border border-gold-500/50 bg-gold-500 px-3 text-xs font-semibold text-navy-950 transition hover:bg-gold-400 disabled:opacity-50"
                >
                  {checkingOut ? "Checking out..." : "Check out"}
                </button>
              )}
              <button
                type="button"
                onClick={logout}
                aria-label="Log out"
                className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1.5 rounded-xl border border-gold-500/30 bg-navy-900 px-2.5 text-xs font-medium text-ivory transition hover:bg-navy-800"
              >
                <LogOut className="h-4 w-4 text-gold-300" />
                <span className="sr-only sm:not-sr-only">Log out</span>
              </button>
            </div>
          </div>

          {/* Language selector */}
          <div className="mt-2.5 flex items-center justify-end gap-2">
            <label className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-gold-500/35 bg-navy-900 px-2.5 text-xs text-ivory">
              <Globe className="h-3.5 w-3.5 shrink-0 text-gold-300" />
              <select
                aria-label="Reply language"
                value={replyLanguage}
                onChange={(e) => void handleLanguageChange(e.target.value as ReplyLanguage)}
                className="min-h-[40px] bg-transparent pr-1 text-xs font-medium text-ivory focus:outline-none"
              >
                {LANGUAGE_OPTIONS.map((opt) => (
                  <option key={opt.code} value={opt.code} className="bg-navy-950 text-ivory">
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {/* Segmented View Switcher (hidden in pre-arrival mode) */}
          {stayInfo?.stay_status !== "upcoming" && (
            <div className="mt-2.5 grid grid-cols-2 gap-1.5 rounded-xl bg-navy-900 p-1">
            <button
              type="button"
              onClick={() => setActiveTab("chat")}
              className={`flex min-h-[44px] items-center justify-center gap-2 rounded-lg text-xs font-semibold transition ${
                activeTab === "chat"
                  ? "bg-gold-500 text-navy-950 shadow-sm"
                  : "text-ivory/80 hover:text-ivory"
              }`}
            >
              <Sparkles className="h-3.5 w-3.5" />
              <span>Concierge</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("requests")}
              className={`flex min-h-[44px] items-center justify-center gap-2 rounded-lg text-xs font-semibold transition ${
                activeTab === "requests"
                  ? "bg-gold-500 text-navy-950 shadow-sm"
                  : "text-ivory/80 hover:text-ivory"
              }`}
            >
              <ClipboardList className="h-3.5 w-3.5" />
              <span>My Requests ({requests.length})</span>
              {pendingConfirmations > 0 && (
                <span className="rounded-full bg-danger px-1.5 py-0.5 text-[10px] font-bold text-white">
                  {pendingConfirmations}
                </span>
              )}
            </button>
          </div>
          )}
        </header>

        {/* Offline / Error Toast */}
        {isOffline && (
          <div className="mx-4 mt-3 flex items-center justify-between gap-2 rounded-xl border border-warning/40 bg-warning/15 px-3 py-2 text-xs text-ink">
            <span className="flex items-center gap-1.5 font-medium">
              <WifiOff className="h-4 w-4 text-warning" />
              You appear offline. Updates will resume when connected.
            </span>
            <button
              type="button"
              onClick={() => {
                void loadChat();
                void loadRequests();
              }}
              className="min-h-[36px] rounded-lg border border-warning/40 px-2.5 font-semibold"
            >
              Retry
            </button>
          </div>
        )}
        {chatError && (
          <div className="px-4 pt-3">
            <Toast tone="danger" message={chatError} />
          </div>
        )}

        {(checkoutDone || stayInfo?.stay_status === "checked_out") && (
          <div className="mx-4 mt-3 rounded-2xl border border-emerald-500/40 bg-emerald-500/10 p-4 text-xs text-navy-950">
            <div className="font-display text-lg font-semibold text-navy-950">
              Thank you for staying with us!
            </div>
            {checkoutDone && (
              <div className="mt-1 text-muted">
                Room {checkoutDone.room_number} checked out · Paid: {checkoutDone.balance.currency}{" "}
                {checkoutDone.balance.amount_paid} · Balance due: {checkoutDone.balance.currency}{" "}
                {checkoutDone.balance.balance_remaining}
              </div>
            )}
            {checkoutDone?.feedback_token && (
              <a
                href={`/f/${checkoutDone.feedback_token}`}
                className="mt-2 inline-block font-semibold text-gold-700 underline"
              >
                Share your feedback
              </a>
            )}
          </div>
        )}

        {/* Main Content */}
        {activeTab === "chat" ? (
          <>
            {pendingConfirmations > 0 && (
              <div className="px-4 pt-3">
                <button
                  type="button"
                  onClick={() => setActiveTab("requests")}
                  className="flex min-h-[44px] w-full items-center justify-between rounded-xl border border-gold-500/50 bg-sand px-3.5 py-2 text-left text-xs font-semibold text-ink transition hover:bg-gold-300/30"
                >
                  <span>
                    {pendingConfirmations} completed{" "}
                    {pendingConfirmations === 1 ? "request awaits" : "requests await"} your
                    confirmation
                  </span>
                  <span className="text-gold-700 underline">Review</span>
                </button>
              </div>
            )}

            <main
              dir={isRtl ? "rtl" : "ltr"}
              lang={replyLanguage}
              className="flex-1 space-y-3.5 overflow-y-auto bg-gradient-to-b from-ivory via-ivory to-sand/50 px-4 py-4"
            >
              {loadingInitial ? (
                <div className="space-y-3 py-2">
                  <Skeleton className="h-16 w-4/5 rounded-2xl" />
                  <Skeleton className="ml-auto h-12 w-3/5 rounded-2xl" />
                  <Skeleton className="h-20 w-4/5 rounded-2xl" />
                </div>
              ) : messages.length === 0 && !sending ? (
                <div className="flex flex-col justify-center py-4">
                  <Card className="border-gold-500/40 bg-ivory p-5">
                    <div className="flex items-center gap-2 text-gold-700">
                      <Sparkles className="h-4 w-4" />
                      <span className="text-xs font-semibold uppercase tracking-wider">
                        Tamam Concierge
                      </span>
                    </div>
                    <h2 className="mt-2 font-display text-2xl font-semibold text-ink">
                      Welcome to Al Noor Grand
                    </h2>
                    <p className="mt-1.5 text-sm leading-relaxed text-muted">
                      Ask for housekeeping, room comfort, dining reservations, or front desk
                      assistance in your preferred language.
                    </p>

                    <div className="mt-4 space-y-2">
                      <p className="text-xs font-semibold uppercase tracking-wider text-muted">
                        Suggested requests
                      </p>
                      {SUGGESTED_REQUESTS[replyLanguage].map((suggestion) => (
                        <button
                          key={suggestion}
                          type="button"
                          dir="auto"
                          onClick={() => void sendMessageText(suggestion)}
                          className="flex min-h-[44px] w-full items-center justify-between gap-3 rounded-xl border border-gold-500/45 bg-sand/70 px-3.5 py-2.5 text-start text-sm font-medium text-ink transition hover:border-gold-700 hover:bg-sand"
                        >
                          <span>{suggestion}</span>
                          <Send className="h-3.5 w-3.5 shrink-0 text-gold-700" />
                        </button>
                      ))}
                    </div>
                  </Card>
                </div>
              ) : (
                messages.map((msg) => {
                  const isUser = msg.role === "user";
                  return (
                    <div
                      key={msg.id}
                      className={`animate-slide-in flex flex-col ${isUser ? "items-end" : "items-start"}`}
                    >
                      <div
                        dir="auto"
                        className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-relaxed shadow-sm ${
                          isUser
                            ? "rounded-be-sm border border-gold-500/40 border-e-4 border-e-gold-500 bg-navy-900 text-ivory"
                            : "rounded-bs-sm border border-gold-500/50 bg-ivory text-ink"
                        }`}
                      >
                        <p className="whitespace-pre-line">{msg.content}</p>

                        {!isUser && msg.tasks_created && msg.tasks_created.length > 0 && (
                          <div className="mt-2.5 flex flex-wrap gap-1.5 border-t border-line pt-2">
                            {msg.tasks_created.map((chip) => (
                              <span
                                key={chip.id}
                                className="inline-flex items-center gap-1 rounded-full border border-gold-500/50 bg-sand px-2.5 py-1 text-[11px] font-semibold text-navy-900"
                              >
                                <CheckCircle2 className="h-3 w-3 text-success" />
                                <span>{chip.title}</span>
                              </span>
                            ))}
                          </div>
                        )}

                        {!isUser && msg.table_cards && msg.table_cards.length > 0 && (
                          <div className="mt-2.5 space-y-2 border-t border-line pt-2">
                            {msg.table_cards.map((tc, idx) => {
                              const cid = tc.card_id || `${tc.restaurant_id}-${tc.date}-${tc.time}-${idx}`;
                              const bookedLabel = reservedCardIds[cid];
                              return (
                                <div
                                  key={cid}
                                  className="rounded-xl border border-gold-500/50 bg-sand/70 p-3 text-xs text-navy-950"
                                >
                                  <div className="font-display text-base font-semibold">
                                    {tc.restaurant_name}
                                  </div>
                                  <div className="mt-0.5 text-muted">
                                    {tc.weekday} {tc.date} · {tc.time} · {tc.party_size} guests
                                  </div>
                                  <div className="mt-1 text-[11px] font-medium text-gold-700">
                                    {tc.confirmation_mode}
                                  </div>
                                  {bookedLabel ? (
                                    <div className="mt-2 inline-flex items-center gap-1 text-[11px] font-semibold text-success">
                                      <CheckCircle2 className="h-3.5 w-3.5" /> Reserved: {bookedLabel}
                                    </div>
                                  ) : (
                                    <Button
                                      type="button"
                                      size="sm"
                                      className="mt-2 w-full"
                                      disabled={reservingCardId === cid}
                                      onClick={() => void handleReserveTableCard(tc)}
                                    >
                                      {reservingCardId === cid ? "Reserving..." : "Reserve"}
                                    </Button>
                                  )}
                                </div>
                              );
                            })}
                          </div>
                        )}

                        {!isUser && msg.checkout_cards && msg.checkout_cards.length > 0 && (
                          <div className="mt-2.5 space-y-2 border-t border-line pt-2">
                            {msg.checkout_cards.map((cc, idx) => (
                              <div
                                key={idx}
                                className="rounded-xl border border-gold-500/50 bg-sand/70 p-3 text-xs text-navy-950"
                              >
                                <div className="font-display text-base font-semibold">
                                  Check out · Room {cc.room_number}
                                </div>
                                <div className="mt-0.5 text-muted">
                                  Standard check-out time: {cc.check_out_time}
                                </div>
                                <div className="mt-1 text-[11px] text-navy-900">
                                  Paid: {cc.balance.currency} {cc.balance.amount_paid} · Balance due:{" "}
                                  {cc.balance.currency} {cc.balance.balance_remaining}
                                </div>
                                {stayInfo?.stay_status !== "checked_out" && (
                                  <Button
                                    type="button"
                                    size="sm"
                                    className="mt-2 w-full"
                                    disabled={checkingOut}
                                    onClick={() => void handleGuestCheckout()}
                                  >
                                    {checkingOut ? "Checking out..." : "Confirm check out"}
                                  </Button>
                                )}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>

                      <span className="mt-1 px-1 text-[11px] text-muted">
                        Web ·{" "}
                        {new Date(msg.created_at).toLocaleTimeString([], {
                          hour: "2-digit",
                          minute: "2-digit",
                        })}
                      </span>
                    </div>
                  );
                })
              )}

              {sending && (
                <div className="flex items-start">
                  <div className="flex items-center gap-2 rounded-2xl rounded-bs-sm border border-gold-500/50 bg-ivory px-4 py-3 text-xs font-medium text-muted shadow-sm">
                    <span className="flex gap-1" aria-hidden="true">
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-gold-700 [animation-delay:-0.2s]" />
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-gold-700 [animation-delay:-0.1s]" />
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-gold-700" />
                    </span>
                    <span>Tamam is typing...</span>
                  </div>
                </div>
              )}
              <div ref={chatEndRef} />
            </main>

            {/* Sticky Composer */}
            <form
              onSubmit={(e) => void handleSend(e)}
              dir={isRtl ? "rtl" : "ltr"}
              lang={replyLanguage}
              className="sticky bottom-0 z-20 border-t border-line bg-ivory/95 px-4 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] backdrop-blur"
            >
              <div className="flex items-center gap-2">
                <input
                  type="text"
                  required
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  placeholder="Message Tamam..."
                  disabled={sending}
                  className="min-h-[44px] flex-1 rounded-xl border border-line bg-white px-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus:border-gold-700 focus:outline-none disabled:opacity-50"
                />
                <Button
                  type="submit"
                  variant="primary"
                  disabled={sending || !input.trim()}
                  aria-label="Send message"
                  className="min-h-[44px] min-w-[44px] px-4"
                >
                  <Send className="h-4 w-4" />
                  <span>Send</span>
                </Button>
              </div>
            </form>
          </>
        ) : (
          /* Requests & Status Timeline View */
          <main className="flex-1 space-y-3 overflow-y-auto px-4 py-4 pb-[calc(1rem+env(safe-area-inset-bottom))]">
            {loadingInitial ? (
              <div className="space-y-3">
                <Skeleton className="h-36 w-full rounded-2xl" />
                <Skeleton className="h-36 w-full rounded-2xl" />
              </div>
            ) : requests.length === 0 ? (
              <EmptyState
                title="No requests yet"
                description="Start a conversation with Tamam in Concierge chat and your requests will appear here with live progress."
                action={
                  <Button
                    type="button"
                    variant="primary"
                    onClick={() => setActiveTab("chat")}
                    className="min-h-[44px]"
                  >
                    Open Concierge Chat
                  </Button>
                }
              />
            ) : (
              <ul className="space-y-3.5">
                {requests.map((req) => {
                  const activeStep = getTimelineStepIndex(req);
                  const isCancelled = req.status === "cancelled";

                  return (
                    <li key={req.id}>
                      <Card className="border-line bg-white p-4">
                        <div className="flex items-start justify-between gap-2">
                          <h3 className="text-sm font-semibold text-ink">{req.title}</h3>
                          <div className="flex shrink-0 flex-wrap items-center justify-end gap-1.5">
                            {req.verification === "confirmed" && (
                              <Badge tone="gold" className="animate-gold-check gap-1">
                                <CheckCircle2 className="h-3.5 w-3.5 text-success" />
                                <span>Done · Verified</span>
                              </Badge>
                            )}
                            {req.verification === "reopened" && (
                              <Badge tone="warning">Reopened</Badge>
                            )}
                            {req.verification === "unconfirmed" && (
                              <Badge tone="neutral">Unconfirmed</Badge>
                            )}
                            <Badge
                              tone={
                                isCancelled
                                  ? "danger"
                                  : req.status === "completed"
                                    ? "success"
                                    : "navy"
                              }
                            >
                              {req.status}
                            </Badge>
                          </div>
                        </div>

                        {req.description && req.description !== req.title && (
                          <p className="mt-1.5 text-xs leading-relaxed text-muted">
                            {req.description}
                          </p>
                        )}

                        {(req.note_en || req.note) && (
                          <div className="mt-2.5 rounded-xl border border-gold-500/35 bg-sand/70 px-3 py-2 text-xs text-ink">
                            <span className="font-semibold text-gold-700">Staff note: </span>
                            <span>{req.note_en || req.note}</span>
                          </div>
                        )}

                        {/* 5-step Status Timeline */}
                        {!isCancelled && (
                          <div className="mt-3.5 rounded-xl border border-line bg-ivory/70 p-3">
                            <div className="grid grid-cols-5 gap-1">
                              {TIMELINE_STEPS.map((label, idx) => {
                                const reached = idx <= activeStep;
                                const isCurrent = idx === activeStep;
                                return (
                                  <div key={label} className="flex flex-col items-center text-center">
                                    <div className="flex w-full items-center">
                                      <div
                                        className={`h-0.5 flex-1 ${
                                          idx === 0
                                            ? "bg-transparent"
                                            : reached
                                              ? "bg-gold-700"
                                              : "bg-line"
                                        }`}
                                      />
                                      <div
                                        className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full border text-[10px] font-bold ${
                                          reached
                                            ? "border-gold-700 bg-navy-900 text-gold-300"
                                            : "border-line bg-white text-muted"
                                        } ${isCurrent ? "ring-2 ring-gold-500/40" : ""}`}
                                      >
                                        {reached ? <Check className="h-3 w-3" /> : idx + 1}
                                      </div>
                                      <div
                                        className={`h-0.5 flex-1 ${
                                          idx === TIMELINE_STEPS.length - 1
                                            ? "bg-transparent"
                                            : idx < activeStep
                                              ? "bg-gold-700"
                                              : "bg-line"
                                        }`}
                                      />
                                    </div>
                                    <span
                                      className={`mt-1.5 text-[10px] leading-tight ${
                                        reached ? "font-semibold text-ink" : "text-muted"
                                      }`}
                                    >
                                      {label}
                                    </span>
                                  </div>
                                );
                              })}
                            </div>
                          </div>
                        )}

                        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
                          <span>Room {req.room ?? "—"}</span>
                          <span className="capitalize">{req.department.replace("_", " ")}</span>
                          {req.assigned_to_name && (
                            <span>Assignee: {req.assigned_to_name.split(" ")[0]}</span>
                          )}
                          {(req.reopen_count ?? 0) > 0 && req.verification !== "reopened" && (
                            <span className="font-semibold text-warning">Reopened</span>
                          )}
                          <span>{new Date(req.created_at).toLocaleString()}</span>
                        </div>

                        {req.verification === "pending" && (
                          <div className="mt-3.5 grid grid-cols-2 gap-2 border-t border-line pt-3">
                            <button
                              type="button"
                              disabled={busyTaskId === req.id}
                              onClick={() => void handleVerification(req.id, "confirm")}
                              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl bg-success px-3 py-2 text-xs font-semibold text-white transition hover:opacity-95 disabled:opacity-50"
                            >
                              <CheckCircle2 className="h-4 w-4" />
                              <span>Yes, resolved</span>
                            </button>
                            <button
                              type="button"
                              disabled={busyTaskId === req.id}
                              onClick={() => void handleVerification(req.id, "report-issue")}
                              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl bg-danger px-3 py-2 text-xs font-semibold text-white transition hover:opacity-95 disabled:opacity-50"
                            >
                              <XCircle className="h-4 w-4" />
                              <span>Not resolved</span>
                            </button>
                          </div>
                        )}
                      </Card>
                    </li>
                  );
                })}
              </ul>
            )}
          </main>
        )}
      </div>
    </div>
  );
}
