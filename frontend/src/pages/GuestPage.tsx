import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  Calendar,
  Check,
  CheckCircle2,
  ClipboardList,
  ExternalLink,
  Globe,
  Home,
  LogOut,
  MapPin,
  MessageSquare,
  Moon,
  Phone,
  Send,
  Sun,
  UtensilsCrossed,
  WifiOff,
  X,
  XCircle,
} from "lucide-react";
import { Badge, Button, Card, EmptyState, Modal, Skeleton, Toast } from "../components/ui";
import { CallbackPhoneWidget } from "../components/CallbackPhoneWidget";
import { useAuth } from "../context/AuthContext";
import { API_URL, ApiError, apiRequest, clearStoredToken } from "../lib/api";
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

interface ExtensionProposalCard {
  card_id?: string;
  type: "extension_proposal";
  booking_code: string;
  room_number: string;
  room_type: string;
  old_check_out: string;
  old_check_out_label: string;
  new_check_out: string;
  new_check_out_label: string;
  extra_nights: number;
  room_available: boolean;
  alternative_rooms: string[];
  price_snapshot: {
    currency: string;
    nightly_rate: number;
    nights: number;
    subtotal: number;
    tax_lines: { name: string; percent: number; amount: number }[];
    per_night_fee: { name: string; total_amount: number } | null;
    total: number;
  };
  policy_text: string;
  auto_approve: boolean;
}

interface EarlyDepartureProposalCard {
  card_id?: string;
  type: "early_departure_proposal";
  booking_code: string;
  room_number: string;
  room_type: string;
  old_check_out: string;
  old_check_out_label: string;
  new_check_out: string;
  new_check_out_label: string;
  departure_time: string;
  unused_nights: number;
  unused_estimate: number;
  currency: string;
  refund_policy: "non_refundable" | "refund_on_request";
  policy_text: string;
}

interface ChatMessage {
  id: string;
  client_message_id?: string | null;
  role: "user" | "assistant";
  content: string;
  tasks_created: ChatTaskChip[];
  table_cards?: TableProposalCard[];
  checkout_cards?: CheckoutProposalCard[];
  extension_cards?: ExtensionProposalCard[];
  early_departure_cards?: EarlyDepartureProposalCard[];
  channel?: string;
  created_at: string;
  status?: "sending" | "sent" | "failed";
}

interface ChatPostResponse {
  id?: string;
  client_message_id?: string | null;
  reply: string;
  tasks_created: TaskItem[];
  table_cards?: TableProposalCard[];
  checkout_cards?: CheckoutProposalCard[];
  extension_cards?: ExtensionProposalCard[];
  early_departure_cards?: EarlyDepartureProposalCard[];
}

interface StayInfoPayload {
  stay_status: string;
  booking_code: string;
  room_number: string;
  room_type: string;
  adults: number;
  children: number;
  check_in: string;
  check_out: string;
  check_in_time: string;
  check_out_time: string;
  hotel_name: string;
  hotel_phone: string;
  hotel_address: string;
  hotel_city: string;
  hotel_country: string;
  hotel_timezone: string;
  currency: string;
  balance: {
    currency: string;
    total_amount: number;
    amount_paid: number;
    balance_remaining: number;
  };
  cancellation_policy_text: string;
  free_cancellation_deadline: string | null;
  manage_token: string | null;
  feedback_token: string | null;
  info_entries: { id: string; title: string; text: string }[];
  restaurants: { id: string; name: string; cuisine: string }[];
  pre_arrival: {
    arrival_time: string;
    special_requests: string;
    airport_pickup: boolean;
    online_check_in: boolean;
  };
}

type ReplyLanguage = "en" | "ar" | "hi" | "ru";
type GuestTab = "chat" | "requests" | "stay" | "dining";
type StayPhase = "pre_arrival" | "in_stay" | "after_stay";

const LANGUAGE_OPTIONS: { code: ReplyLanguage; label: string }[] = [
  { code: "en", label: "English" },
  { code: "ar", label: "العربية" },
  { code: "hi", label: "हिन्दी" },
  { code: "ru", label: "Русский" },
];

const PHASE_CHIPS: Record<StayPhase, { label: string; message: string }[]> = {
  pre_arrival: [
    { label: "Early check-in", message: "Can I request an early check-in?" },
    { label: "Airport pickup", message: "How do I arrange an airport pickup?" },
    { label: "Baby cot", message: "Could you add a baby cot to my room?" },
    { label: "Dietary needs", message: "I have dietary requirements for my stay." },
    { label: "How to get there", message: "How do I get to the hotel?" },
    { label: "Cancellation policy", message: "What is my cancellation policy?" },
  ],
  in_stay: [
    { label: "Extra towels", message: "Please send two extra bath towels to my room." },
    { label: "AC check", message: "The AC feels warm — could engineering check it?" },
    { label: "Table for two", message: "I'd like a table for two tonight." },
    { label: "Late check-out", message: "Can I request a late check-out?" },
    { label: "Wi-Fi", message: "What are the Wi-Fi details?" },
  ],
  after_stay: [
    { label: "Leave feedback", message: "Where can I leave feedback for my stay?" },
    { label: "Lost property", message: "I may have left an item in my room." },
    { label: "Invoice", message: "How can I get a copy of my stay invoice?" },
  ],
};

const TIMELINE_STEPS = ["Received", "Assigned", "In progress", "Done", "Confirmed"] as const;

function getTimelineStepIndex(task: TaskItem): number {
  if (task.verification === "confirmed") return 4;
  if (task.status === "completed") return 3;
  if (task.status === "acknowledged") return 2;
  if (task.status === "assigned") return 1;
  return 0;
}

function formatTime12h(hhmm: string): string {
  const [hStr, mStr] = hhmm.split(":");
  const h = Number(hStr);
  const m = Number(mStr || 0);
  if (Number.isNaN(h)) return hhmm;
  const suffix = h >= 12 ? "PM" : "AM";
  const h12 = h % 12 || 12;
  return `${h12}:${String(m).padStart(2, "0")} ${suffix}`;
}

function formatHotelDate(isoDate: string, tz: string, locale: string): string {
  if (!isoDate) return "";
  try {
    const dt = new Date(`${isoDate.slice(0, 10)}T12:00:00Z`);
    const todayIso = new Intl.DateTimeFormat("en-CA", { timeZone: tz }).format(new Date());
    if (isoDate.slice(0, 10) === todayIso) return "today";
    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    const tomorrowIso = new Intl.DateTimeFormat("en-CA", { timeZone: tz }).format(tomorrow);
    if (isoDate.slice(0, 10) === tomorrowIso) return "tomorrow";
    return new Intl.DateTimeFormat(locale, {
      timeZone: tz,
      weekday: "short",
      day: "numeric",
      month: "short",
    }).format(dt);
  } catch {
    return isoDate;
  }
}

function formatHotelDateTime(iso: string | null, tz: string, locale: string): string {
  if (!iso) return "—";
  try {
    return new Intl.DateTimeFormat(locale, {
      timeZone: tz,
      weekday: "short",
      day: "numeric",
      month: "short",
      hour: "numeric",
      minute: "2-digit",
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

/**
 * Phone-first Guest Stay PWA (360-430px) with slim 56px header, avatar menu,
 * bottom tab bar, phase-aware Concierge, Requests, My Stay, and Dining.
 */
export function GuestPage() {
  const { user, logout } = useAuth();
  const [activeTab, setActiveTab] = useState<GuestTab>("chat");
  const [requestsFilter, setRequestsFilter] = useState<"active" | "completed">("active");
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
  const [phonePanelOpen, setPhonePanelOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [emergencySheetOpen, setEmergencySheetOpen] = useState(false);
  const [darkTheme, setDarkTheme] = useState(false);
  const [viewportHeight, setViewportHeight] = useState<number | null>(null);
  const [stayInfo, setStayInfo] = useState<StayInfoPayload | null>(null);
  const [preArrival, setPreArrival] = useState({
    arrival_time: "",
    special_requests: "",
    airport_pickup: false,
    online_check_in: false,
  });
  const [savingPreArrival, setSavingPreArrival] = useState(false);
  const [isOffline, setIsOffline] = useState(() =>
    typeof navigator !== "undefined" ? !navigator.onLine : false,
  );
  const chatEndRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const isRtl = replyLanguage === "ar";
  const locale = replyLanguage === "ar" ? "ar-AE" : replyLanguage === "hi" ? "hi-IN" : replyLanguage === "ru" ? "ru-RU" : "en-GB";
  const hotelName = stayInfo?.hotel_name || user?.hotel_name || "Your Stay";
  const hotelTz = stayInfo?.hotel_timezone || "UTC";
  const firstName = useMemo(() => (user?.name || "Guest").trim().split(/\s+/)[0] || "Guest", [user?.name]);
  const initials = useMemo(() => {
    const parts = (user?.name || "G").trim().split(/\s+/);
    return parts.slice(0, 2).map((p) => p[0]?.toUpperCase() || "").join("") || "G";
  }, [user?.name]);

  const phase: StayPhase = useMemo(() => {
    const st = stayInfo?.stay_status || user?.stay_status || "in_house";
    if (st === "upcoming") return "pre_arrival";
    if (st === "checked_out") return "after_stay";
    return "in_stay";
  }, [stayInfo?.stay_status, user?.stay_status]);

  const roomNumber = useMemo(
    () => stayInfo?.room_number || user?.room || requests.find((i) => i.room)?.room || "",
    [stayInfo?.room_number, user?.room, requests],
  );
  const openRequestsCount = useMemo(
    () => requests.filter((r) => r.status !== "completed" && r.status !== "cancelled").length,
    [requests],
  );
  const tablesEnabled = Boolean(user?.modules?.tables);

  const headerSubtitle = useMemo(() => {
    if (!stayInfo) return "Loading stay...";
    if (phase === "pre_arrival") {
      const ciRel = formatHotelDate(stayInfo.check_in, hotelTz, locale);
      return ciRel === "today"
        ? `Check-in today, ${formatTime12h(stayInfo.check_in_time)}`
        : `Arrives ${ciRel}`;
    }
    if (phase === "after_stay") {
      return "Thanks for staying";
    }
    const coRel = formatHotelDate(stayInfo.check_out, hotelTz, locale);
    return `${roomNumber ? `Room ${roomNumber} · ` : ""}Check-out ${coRel}, ${formatTime12h(stayInfo.check_out_time)}`;
  }, [stayInfo, phase, hotelTz, locale, roomNumber]);

  const chatRevision = useRef(0);
  const loadChat = useCallback(async () => {
    const revision = ++chatRevision.current;
    try {
      const serverMsgs = await apiRequest<ChatMessage[]>("/guest/chat");
      if (revision !== chatRevision.current) return;
      setMessages((prev) => {
        const serverIds = new Set(serverMsgs.map((m) => m.id));
        const serverClientIds = new Set(
          serverMsgs.map((m) => m.client_message_id).filter((x): x is string => Boolean(x)),
        );
        const normalizedServer = serverMsgs.map((m) => ({ ...m, status: "sent" as const }));
        const unsyncedLocal = prev.filter((m) => {
          if (serverIds.has(m.id)) return false;
          if (m.client_message_id && serverClientIds.has(m.client_message_id)) return false;
          return m.status === "sending" || m.status === "failed" || m.id.startsWith("reply-");
        });
        return [...normalizedServer, ...unsyncedLocal];
      });
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, []);

  const loadRequests = useCallback(async () => {
    try {
      const data = await apiRequest<TaskItem[]>("/guest/requests");
      setRequests(data);
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, []);

  const loadStayInfo = useCallback(async (refresh = false) => {
    try {
      const data = await apiRequest<StayInfoPayload>("/guest/stay-info");
      setStayInfo(data);
      if (!refresh && data.pre_arrival) setPreArrival(data.pre_arrival);
    } catch {
      // Ignore transient errors.
    }
  }, []);

  const loadLanguage = useCallback(async () => {
    try {
      const data = await apiRequest<{ reply_language: ReplyLanguage }>("/guest/language");
      if (data.reply_language) setReplyLanguage(data.reply_language);
    } catch {
      // Default to English.
    }
  }, []);

  useEffect(() => {
    if (phase === "after_stay" || checkingOut) return;
    let active = true;
    async function init() {
      await Promise.all([loadLanguage(), loadChat(), loadRequests(), loadStayInfo()]);
      if (active) setLoadingInitial(false);
    }
    void init();
    const timer = window.setInterval(() => {
      void loadChat();
      void loadRequests();
      if (phase === "pre_arrival") void loadStayInfo(true);
    }, 5000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [loadLanguage, loadChat, loadRequests, loadStayInfo, phase, checkingOut]);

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

  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return;
    const onResize = () => setViewportHeight(vv.height);
    onResize();
    vv.addEventListener("resize", onResize);
    return () => vv.removeEventListener("resize", onResize);
  }, []);

  useEffect(() => {
    if (activeTab === "chat") {
      chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, sending, activeTab]);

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
      setChatError(err instanceof ApiError ? err.message : "Failed to update request");
    } finally {
      setBusyTaskId(null);
    }
  }

  async function sendMessageText(rawText: string, retryClientMessageId?: string) {
    const text = rawText.trim();
    if (!text || sending) return;
    const clientMsgId =
      retryClientMessageId ||
      (typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : `c-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`);

    if (retryClientMessageId) {
      setMessages((prev) =>
        prev.map((m) =>
          m.client_message_id === retryClientMessageId || m.id === retryClientMessageId
            ? { ...m, status: "sending" }
            : m,
        ),
      );
    } else {
      setMessages((prev) => [
        ...prev,
        {
          id: clientMsgId,
          client_message_id: clientMsgId,
          role: "user",
          content: text,
          tasks_created: [],
          created_at: new Date().toISOString(),
          status: "sending",
        },
      ]);
      setInput("");
      if (textareaRef.current) textareaRef.current.style.height = "44px";
    }

    setSending(true);
    setChatError(null);
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => controller.abort(), 30000);
    try {
      const res = await apiRequest<ChatPostResponse>("/guest/chat", {
        method: "POST",
        body: JSON.stringify({ message: text, client_message_id: clientMsgId }),
        signal: controller.signal,
      });
      window.clearTimeout(timeoutId);
      setSending(false);
      // Ignore a poll that began before this reply committed.
      chatRevision.current += 1;
      setMessages((prev) => {
        const updated = prev.map((m) =>
          m.client_message_id === clientMsgId || m.id === clientMsgId
            ? { ...m, status: "sent" as const }
            : m,
        );
        const replyId = res.id || `reply-${clientMsgId}`;
        if (updated.some((m) => m.id === replyId)) return updated;
        return [
          ...updated,
          {
            id: replyId,
            role: "assistant" as const,
            content: res.reply,
            tasks_created: res.tasks_created.map((t) => ({ id: t.id, title: t.title })),
            table_cards: res.table_cards || [],
            checkout_cards: res.checkout_cards || [],
            extension_cards: res.extension_cards || [],
            early_departure_cards: res.early_departure_cards || [],
            created_at: new Date().toISOString(),
            status: "sent" as const,
          },
        ];
      });
      await loadRequests();
    } catch {
      window.clearTimeout(timeoutId);
      setSending(false);
      setMessages((prev) =>
        prev.map((m) =>
          m.client_message_id === clientMsgId || m.id === clientMsgId
            ? { ...m, status: "failed" }
            : m,
        ),
      );
    }
  }

  async function handleCancelRequest(taskId: string) {
    setBusyTaskId(taskId);
    setChatError(null);
    try {
      await apiRequest(`/guest/requests/${taskId}/cancel`, { method: "POST" });
      await loadRequests();
    } catch (err) {
      setChatError(err instanceof ApiError ? err.message : "Failed to cancel request");
    } finally {
      setBusyTaskId(null);
    }
  }

  async function handleSend(e: FormEvent) {
    e.preventDefault();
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
      // Checkout ends the stay session. Use the receipt instead of polling with a revoked token.
      const receipt = await apiRequest<{ feedback_token: string | null }>("/guest/checkout", { method: "POST" });
      clearStoredToken();
      setStayInfo((current) => current && {
        ...current, stay_status: "checked_out", feedback_token: receipt.feedback_token,
      });
      setActiveTab("stay");
    } catch (err) {
      setChatError(err instanceof ApiError ? err.message : "Could not complete check-out");
    } finally {
      setCheckingOut(false);
    }
  }

  async function handleRequestExtensionCard(card: ExtensionProposalCard) {
    const cid = card.card_id || `ext-${card.new_check_out}`;
    if (reservingCardId || reservedCardIds[cid]) return;
    setReservingCardId(cid);
    setChatError(null);
    try {
      const targetRoom = card.room_available ? card.room_number : card.alternative_rooms[0];
      const extRes = await apiRequest<{ status: string; payment_url?: string }>("/guest/stay-extension", {
        method: "POST",
        body: JSON.stringify({
          new_check_out: card.new_check_out,
          target_room_number: targetRoom || undefined,
        }),
      });
      setReservedCardIds((prev) => ({
        ...prev,
        [cid]: extRes.status === "approved_awaiting_payment" ? "Approved · Payment link sent" : "Requested",
      }));
      await Promise.all([loadStayInfo(), loadChat()]);
    } catch (err) {
      setChatError(err instanceof ApiError ? err.message : "Could not request stay extension");
    } finally {
      setReservingCardId(null);
    }
  }

  async function handleConfirmEarlyDepartureCard(card: EarlyDepartureProposalCard, requestRefund: boolean) {
    const cid = card.card_id || `edp-${card.new_check_out}`;
    if (reservingCardId || reservedCardIds[cid]) return;
    setReservingCardId(cid);
    setChatError(null);
    try {
      await apiRequest("/guest/early-departure", {
        method: "POST",
        body: JSON.stringify({
          date: card.new_check_out,
          time: card.departure_time,
          request_refund: requestRefund,
        }),
      });
      setReservedCardIds((prev) => ({ ...prev, [cid]: "Check-out updated" }));
      await Promise.all([loadStayInfo(), loadChat(), loadRequests()]);
    } catch (err) {
      setChatError(err instanceof ApiError ? err.message : "Could not update check-out date");
    } finally {
      setReservingCardId(null);
    }
  }

  async function savePreArrivalChecklist(patch: Partial<typeof preArrival>) {
    const next = { ...preArrival, ...patch };
    setPreArrival(next);
    setSavingPreArrival(true);
    try {
      const saved = await apiRequest<typeof preArrival>("/guest/pre-arrival", {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      setPreArrival(saved);
    } finally {
      setSavingPreArrival(false);
    }
  }

  const filteredRequests = useMemo(() => {
    return requests.filter((r) => {
      const done = r.status === "completed" || r.status === "cancelled";
      return requestsFilter === "completed" ? done : !done;
    });
  }, [requests, requestsFilter]);

  const shellSurface = darkTheme ? "bg-navy-950 text-ivory" : "bg-ivory text-ink";
  const cardSurface = darkTheme ? "border-gold-500/25 bg-navy-900 text-ivory" : "border-line bg-white text-ink";
  const assistantBubble = "border border-[#C9A24B]/45 bg-navy-950 text-ivory";

  const phaseWelcomeLine =
    phase === "pre_arrival"
      ? "I can help with arrival prep, room requests, and hotel info before you arrive."
      : phase === "after_stay"
        ? "I can help with post-stay feedback, invoices, or lost property."
        : "Ask for housekeeping, room comfort, dining, or front desk assistance.";

  return (
    <div
      className={`min-h-[100dvh] ${darkTheme ? "bg-navy-950" : "bg-sand/60"}`}
      style={viewportHeight ? { height: `${viewportHeight}px` } : undefined}
    >
      <div
        className={`mx-auto flex h-full min-h-[100dvh] w-full max-w-[430px] flex-col sm:border-x sm:border-line ${shellSurface}`}
      >
        {/* Slim 56px Header */}
        <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center justify-between gap-2 border-b border-gold-500/25 bg-navy-950 px-3.5 text-ivory">
          <div className="min-w-0 flex-1">
            <h1 className="truncate font-display text-lg font-semibold leading-tight text-gold-300">
              {hotelName}
            </h1>
            <p className="truncate text-[11px] text-ivory/75">{headerSubtitle}</p>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            {phase === "in_stay" && (
              <button
                type="button"
                aria-label="Emergency"
                onClick={() => setEmergencySheetOpen(true)}
                className="inline-flex h-11 w-11 items-center justify-center rounded-full bg-danger/90 text-white transition hover:bg-danger"
              >
                <AlertTriangle className="h-4 w-4" />
              </button>
            )}
            <button
              type="button"
              aria-label="Guest menu"
              onClick={() => setMenuOpen((v) => !v)}
              className="inline-flex h-11 w-11 items-center justify-center rounded-full border border-gold-500/45 bg-navy-900 text-xs font-semibold text-gold-300 transition hover:bg-navy-800"
            >
              {initials}
            </button>
          </div>
        </header>

        {/* Avatar Menu Sheet */}
        {menuOpen && (
          <div
            className="fixed inset-0 z-40 flex items-start justify-center bg-black/50 pt-16"
            onClick={() => setMenuOpen(false)}
          >
            <div
              className="mx-3 w-full max-w-[400px] space-y-3 rounded-2xl border border-gold-500/35 bg-navy-950 p-4 text-sm text-ivory shadow-royal-lg"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between border-b border-gold-500/20 pb-2.5">
                <div>
                  <div className="font-semibold">{user?.name}</div>
                  <div className="text-xs text-slate-400">{stayInfo?.booking_code || "Stay guest"}</div>
                </div>
                <button
                  type="button"
                  aria-label="Close menu"
                  onClick={() => setMenuOpen(false)}
                  className="inline-flex h-11 w-11 items-center justify-center rounded-full text-slate-400 hover:bg-white/10"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <label className="flex min-h-[44px] items-center justify-between gap-2 rounded-xl border border-gold-500/20 bg-navy-900 px-3">
                <span className="flex items-center gap-2 text-xs">
                  <Globe className="h-4 w-4 text-gold-300" /> Language
                </span>
                <select
                  aria-label="Reply language"
                  value={replyLanguage}
                  onChange={(e) => void handleLanguageChange(e.target.value as ReplyLanguage)}
                  className="bg-transparent text-xs font-semibold text-gold-300 focus:outline-none"
                >
                  {LANGUAGE_OPTIONS.map((opt) => (
                    <option key={opt.code} value={opt.code} className="bg-navy-950 text-ivory">
                      {opt.label}
                    </option>
                  ))}
                </select>
              </label>

              <button
                type="button"
                onClick={() => {
                  setActiveTab("stay");
                  setMenuOpen(false);
                }}
                className="flex min-h-[44px] w-full items-center gap-2 rounded-xl border border-gold-500/20 bg-navy-900 px-3 text-xs font-medium hover:bg-navy-800"
              >
                <Home className="h-4 w-4 text-gold-300" /> My booking & hotel info
              </button>

              {stayInfo?.hotel_phone && (
                <a
                  href={`tel:${stayInfo.hotel_phone}`}
                  className="flex min-h-[44px] w-full items-center gap-2 rounded-xl border border-gold-500/20 bg-navy-900 px-3 text-xs font-medium hover:bg-navy-800"
                >
                  <Phone className="h-4 w-4 text-gold-300" /> Contact hotel ({stayInfo.hotel_phone})
                </a>
              )}

              <button
                type="button"
                onClick={() => setDarkTheme((d) => !d)}
                className="flex min-h-[44px] w-full items-center justify-between rounded-xl border border-gold-500/20 bg-navy-900 px-3 text-xs font-medium hover:bg-navy-800"
              >
                <span className="flex items-center gap-2">
                  {darkTheme ? <Sun className="h-4 w-4 text-gold-300" /> : <Moon className="h-4 w-4 text-gold-300" />}
                  {darkTheme ? "Switch to Ivory theme" : "Switch to Dark theme"}
                </span>
              </button>

              <button
                type="button"
                onClick={logout}
                className="flex min-h-[44px] w-full items-center gap-2 rounded-xl border border-danger/40 bg-danger/10 px-3 text-xs font-semibold text-red-200 hover:bg-danger/20"
              >
                <LogOut className="h-4 w-4" /> Log out
              </button>
            </div>
          </div>
        )}

        {/* Emergency Confirmation Sheet */}
        <Modal
          open={emergencySheetOpen}
          onClose={() => setEmergencySheetOpen(false)}
          title="Emergency Assistance"
          subtitle="This immediately alerts hotel security and the front desk."
        >
          <div className="space-y-3">
            <p className="text-xs text-slate-300">
              Confirm if you need urgent medical, fire, or security assistance in{" "}
              {roomNumber ? `Room ${roomNumber}` : "your room"}.
            </p>
            <div className="grid grid-cols-2 gap-2">
              <Button variant="secondary" onClick={() => setEmergencySheetOpen(false)}>
                Cancel
              </Button>
              <button
                type="button"
                onClick={() => {
                  setEmergencySheetOpen(false);
                  setActiveTab("chat");
                  void sendMessageText("Emergency! Please send urgent help to my room immediately.");
                }}
                className="min-h-[44px] rounded-xl bg-danger px-4 text-xs font-semibold text-white"
              >
                Send Emergency Alert
              </button>
            </div>
          </div>
        </Modal>

        {/* Offline / Error banners */}
        {isOffline && (
          <div className="mx-3 mt-2 flex items-center justify-between gap-2 rounded-xl border border-warning/40 bg-warning/15 px-3 py-2 text-xs">
            <span className="flex items-center gap-1.5 font-medium">
              <WifiOff className="h-4 w-4 text-warning" /> Offline — updates paused.
            </span>
            <button
              type="button"
              onClick={() => {
                void loadChat();
                void loadRequests();
                void loadStayInfo();
              }}
              className="min-h-[36px] rounded-lg border border-warning/40 px-2.5 font-semibold"
            >
              Retry
            </button>
          </div>
        )}
        {chatError && (
          <div className="px-3 pt-2">
            <Toast tone="danger" message={chatError} />
          </div>
        )}

        {/* TAB 1: CONCIERGE */}
        {activeTab === "chat" && (
          <>
            <main
              dir={isRtl ? "rtl" : "ltr"}
              lang={replyLanguage}
              className="flex-1 space-y-3 overflow-y-auto px-3.5 py-3"
            >
              {loadingInitial ? (
                <div className="space-y-3">
                  <Skeleton className="h-24 w-4/5 rounded-2xl" />
                  <Skeleton className="ms-auto h-14 w-3/5 rounded-2xl" />
                  <Skeleton className="h-20 w-3/4 rounded-2xl" />
                </div>
              ) : (
                <>
                  {/* First Assistant Welcome Bubble */}
                  <div className="flex items-start gap-2">
                    <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-gold-500/50 bg-navy-950 font-display text-sm font-semibold text-gold-300">
                      T
                    </span>
                    <div className={`max-w-[85%] rounded-2xl rounded-bs-sm px-3.5 py-2.5 text-sm shadow-sm ${assistantBubble}`}>
                      <p className="font-medium">
                        Hi {firstName}, welcome to {hotelName}.
                      </p>
                      <p className="mt-1 text-xs opacity-85">{phaseWelcomeLine}</p>
                      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-gold-500/20 pt-2 text-[11px] opacity-80">
                        <span>AI assistant · hotel team on call</span>
                        <div className="flex items-center gap-3">
                          {user?.modules?.voice && (
                            <button
                              type="button"
                              onClick={() => setPhonePanelOpen((v) => !v)}
                              className="inline-flex items-center gap-1 font-semibold text-gold-700 underline"
                            >
                              <Phone className="h-3 w-3" /> Talk to Tamam by phone
                            </button>
                          )}
                          {stayInfo?.hotel_phone ? (
                            <a href={`tel:${stayInfo.hotel_phone}`} className="font-semibold text-gold-700 underline">
                              Talk to front desk
                            </a>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setActiveTab("stay")}
                              className="font-semibold text-gold-700 underline"
                            >
                              Talk to front desk
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>

                  {phonePanelOpen && (
                    <CallbackPhoneWidget
                      mode="guest"
                      onClose={() => setPhonePanelOpen(false)}
                      onCardsReceived={() => void loadChat()}
                    />
                  )}

                  {messages.map((msg, idx) => {
                    const isUser = msg.role === "user";
                    const prev = messages[idx - 1];
                    const showTime =
                      !prev ||
                      prev.role !== msg.role ||
                      new Date(msg.created_at).getTime() - new Date(prev.created_at).getTime() > 120000;

                    return (
                      <div
                        key={msg.id}
                        className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}
                      >
                        <div
                          dir="auto"
                          className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed shadow-sm ${
                            isUser
                              ? "rounded-be-sm bg-[#C9A24B] font-medium text-navy-950"
                              : `rounded-bs-sm ${assistantBubble}`
                          }`}
                        >
                          <p className="whitespace-pre-line">{msg.content}</p>

                          {!isUser && msg.tasks_created && msg.tasks_created.length > 0 && (
                            <div className="mt-2 flex flex-wrap gap-1.5 border-t border-gold-500/20 pt-2">
                              {msg.tasks_created.map((chip) => (
                                <span
                                  key={chip.id}
                                  className="inline-flex items-center gap-1 rounded-full border border-gold-500/45 bg-sand/70 px-2.5 py-0.5 text-[11px] font-semibold text-navy-950"
                                >
                                  <CheckCircle2 className="h-3 w-3 text-success" />
                                  <span>{chip.title}</span>
                                </span>
                              ))}
                            </div>
                          )}

                          {!isUser && msg.table_cards && msg.table_cards.length > 0 && (
                            <div className="mt-2.5 space-y-2 border-t border-gold-500/20 pt-2">
                              {msg.table_cards.map((tc, cIdx) => {
                                const cid = tc.card_id || `${tc.restaurant_id}-${tc.date}-${tc.time}-${cIdx}`;
                                const bookedLabel = reservedCardIds[cid];
                                return (
                                  <div
                                    key={cid}
                                    className="rounded-xl border border-gold-500/45 bg-sand/60 p-3 text-xs text-navy-950"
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
                                        className="mt-2 min-h-[44px] w-full"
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
                            <div className="mt-2.5 space-y-2 border-t border-gold-500/20 pt-2">
                              {msg.checkout_cards.map((cc, cIdx) => (
                                <div
                                  key={cIdx}
                                  className="rounded-xl border border-gold-500/45 bg-sand/60 p-3 text-xs text-navy-950"
                                >
                                  <div className="font-display text-base font-semibold">
                                    Check out · Room {cc.room_number}
                                  </div>
                                  <div className="mt-0.5 text-muted">
                                    Standard check-out time: {formatTime12h(cc.check_out_time)}
                                  </div>
                                  <div className="mt-1 text-[11px] text-navy-900">
                                    Paid: {cc.balance.currency} {cc.balance.amount_paid} · Balance due:{" "}
                                    {cc.balance.currency} {cc.balance.balance_remaining}
                                  </div>
                                  {phase !== "after_stay" && (
                                    <Button
                                      type="button"
                                      size="sm"
                                      className="mt-2 min-h-[44px] w-full"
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

                          {!isUser && msg.extension_cards && msg.extension_cards.length > 0 && (
                            <div className="mt-2.5 space-y-2 border-t border-gold-500/20 pt-2">
                              {msg.extension_cards.map((ec, cIdx) => {
                                const cid = ec.card_id || `ext-${ec.new_check_out}-${cIdx}`;
                                const doneLabel = reservedCardIds[cid];
                                return (
                                  <div
                                    key={cid}
                                    className="rounded-xl border border-gold-500/45 bg-sand/60 p-3 text-xs text-navy-950"
                                  >
                                    <div className="font-display text-base font-semibold">
                                      Extend Stay · +{ec.extra_nights} night{ec.extra_nights > 1 ? "s" : ""}
                                    </div>
                                    <div className="mt-0.5 text-muted">
                                      {ec.old_check_out_label} → {ec.new_check_out_label}
                                    </div>
                                    <div className="mt-1 text-[11px] text-navy-900">
                                      {ec.room_available
                                        ? `Same room ${ec.room_number} (${ec.room_type}) available`
                                        : `Room ${ec.room_number} taken · Move to ${ec.room_type} (${ec.alternative_rooms.join(", ")})`}
                                    </div>
                                    <div className="mt-1.5 space-y-0.5 border-t border-gold-500/20 pt-1.5 text-[11px]">
                                      <div>
                                        {ec.extra_nights} night(s) × {ec.price_snapshot.currency}{" "}
                                        {ec.price_snapshot.nightly_rate}: {ec.price_snapshot.currency}{" "}
                                        {ec.price_snapshot.subtotal}
                                      </div>
                                      {ec.price_snapshot.tax_lines.map((t, tIdx) => (
                                        <div key={tIdx} className="text-muted">
                                          {t.name} ({t.percent}%): {ec.price_snapshot.currency} {t.amount}
                                        </div>
                                      ))}
                                      <div className="font-semibold text-navy-950">
                                        Total: {ec.price_snapshot.currency} {ec.price_snapshot.total}
                                      </div>
                                    </div>
                                    <div className="mt-1 text-[11px] text-muted">{ec.policy_text}</div>
                                    {doneLabel ? (
                                      <div className="mt-2 inline-flex items-center gap-1 text-[11px] font-semibold text-success">
                                        <CheckCircle2 className="h-3.5 w-3.5" /> {doneLabel}
                                      </div>
                                    ) : (
                                      <Button
                                        type="button"
                                        size="sm"
                                        className="mt-2 min-h-[44px] w-full"
                                        disabled={reservingCardId === cid}
                                        onClick={() => void handleRequestExtensionCard(ec)}
                                      >
                                        {reservingCardId === cid ? "Submitting..." : "Request extension"}
                                      </Button>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          )}

                          {!isUser && msg.early_departure_cards && msg.early_departure_cards.length > 0 && (
                            <div className="mt-2.5 space-y-2 border-t border-gold-500/20 pt-2">
                              {msg.early_departure_cards.map((ed, cIdx) => {
                                const cid = ed.card_id || `edp-${ed.new_check_out}-${cIdx}`;
                                const doneLabel = reservedCardIds[cid];
                                return (
                                  <div
                                    key={cid}
                                    className="rounded-xl border border-gold-500/45 bg-sand/60 p-3 text-xs text-navy-950"
                                  >
                                    <div className="font-display text-base font-semibold">
                                      Early Departure · Room {ed.room_number}
                                    </div>
                                    <div className="mt-0.5 text-muted">
                                      New check-out: {ed.new_check_out_label} ({ed.departure_time})
                                    </div>
                                    <div className="mt-1 text-[11px] text-navy-900">
                                      Unused nights: {ed.unused_nights} ({ed.currency} {ed.unused_estimate})
                                    </div>
                                    <div className="mt-1 text-[11px] text-muted">{ed.policy_text}</div>
                                    {doneLabel ? (
                                      <div className="mt-2 inline-flex items-center gap-1 text-[11px] font-semibold text-success">
                                        <CheckCircle2 className="h-3.5 w-3.5" /> {doneLabel}
                                      </div>
                                    ) : (
                                      <div className="mt-2 space-y-1.5">
                                        <Button
                                          type="button"
                                          size="sm"
                                          className="min-h-[44px] w-full"
                                          disabled={reservingCardId === cid}
                                          onClick={() =>
                                            void handleConfirmEarlyDepartureCard(
                                              ed,
                                              ed.refund_policy === "refund_on_request",
                                            )
                                          }
                                        >
                                          {reservingCardId === cid ? "Updating..." : "Check out earlier"}
                                        </Button>
                                      </div>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          )}
                        </div>

                        {isUser && msg.status === "sending" && (
                          <span className="mt-1 px-1 text-[10px] text-muted">Sending...</span>
                        )}
                        {isUser && msg.status === "failed" && (
                          <button
                            type="button"
                            onClick={() => void sendMessageText(msg.content, msg.client_message_id || msg.id)}
                            className="mt-1 px-1 text-[11px] font-semibold text-danger underline"
                          >
                            Not sent. Tap to retry
                          </button>
                        )}
                        {showTime && msg.status !== "failed" && (
                          <span className="mt-1 px-1 text-[10px] text-muted">
                            {new Date(msg.created_at).toLocaleTimeString(locale, {
                              hour: "numeric",
                              minute: "2-digit",
                            })}
                          </span>
                        )}
                      </div>
                    );
                  })}

                  {sending && (
                    <div className="flex items-start">
                      <div className={`flex items-center gap-2 rounded-2xl rounded-bs-sm px-3.5 py-2.5 text-xs ${assistantBubble}`}>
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
                </>
              )}
            </main>

            {/* Horizontal Phase Suggested Chips + Auto-growing Composer */}
            <div className="shrink-0 border-t border-line/70 bg-inherit px-3 pt-2 pb-2">
              <div className="mb-2 flex gap-1.5 overflow-x-auto pb-1 no-scrollbar">
                {PHASE_CHIPS[phase].map((chip) => (
                  <button
                    key={chip.label}
                    type="button"
                    disabled={sending}
                    onClick={() => void sendMessageText(chip.message)}
                    className="min-h-[36px] shrink-0 rounded-full border border-gold-500/45 bg-navy-950 px-3 text-xs font-medium text-gold-300 transition hover:bg-navy-900 disabled:opacity-50"
                  >
                    {chip.label}
                  </button>
                ))}
              </div>
              <form onSubmit={(e) => void handleSend(e)} dir={isRtl ? "rtl" : "ltr"} className="flex items-end gap-2">
                <textarea
                  ref={textareaRef}
                  rows={1}
                  value={input}
                  onChange={(e) => {
                    setInput(e.target.value);
                    e.target.style.height = "44px";
                    e.target.style.height = `${Math.min(112, e.target.scrollHeight)}px`;
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      void sendMessageText(input);
                    }
                  }}
                  placeholder={`Message ${hotelName}...`}
                  disabled={sending}
                  className="min-h-[44px] max-h-28 flex-1 resize-none rounded-2xl border border-line bg-white px-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus:border-gold-700 focus:outline-none disabled:opacity-50"
                />
                <button
                  type="submit"
                  aria-label="Send message"
                  disabled={sending || !input.trim()}
                  className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-gold-500 text-navy-950 transition hover:bg-gold-400 disabled:opacity-40"
                >
                  <Send className="h-4 w-4" />
                </button>
              </form>
            </div>
          </>
        )}

        {/* TAB 2: REQUESTS */}
        {activeTab === "requests" && (
          <main className="flex-1 space-y-3 overflow-y-auto px-3.5 py-3">
            <div className="grid grid-cols-2 gap-1.5 rounded-xl bg-navy-950 p-1">
              {(["active", "completed"] as const).map((k) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setRequestsFilter(k)}
                  className={`min-h-[44px] rounded-lg text-xs font-semibold capitalize transition ${
                    requestsFilter === k ? "bg-gold-500 text-navy-950" : "text-ivory/80"
                  }`}
                >
                  {k}
                </button>
              ))}
            </div>

            {loadingInitial ? (
              <div className="space-y-3">
                <Skeleton className="h-36 w-full rounded-2xl" />
                <Skeleton className="h-36 w-full rounded-2xl" />
              </div>
            ) : filteredRequests.length === 0 ? (
              <EmptyState
                title={`No ${requestsFilter} requests`}
                description="Message Tamam in Concierge whenever you need housekeeping, maintenance, or front desk help."
                action={
                  <Button type="button" onClick={() => setActiveTab("chat")} className="min-h-[44px]">
                    Ask Tamam
                  </Button>
                }
              />
            ) : (
              <ul className="space-y-3">
                {filteredRequests.map((req) => {
                  const activeStep = getTimelineStepIndex(req);
                  const isCancelled = req.status === "cancelled";
                  const reopened = req.verification === "reopened" || (req.reopen_count ?? 0) > 0;
                  return (
                    <li key={req.id}>
                      <Card className={`p-4 ${cardSurface}`}>
                        <div className="flex items-start justify-between gap-2">
                          <h3 className="text-sm font-semibold">{req.title}</h3>
                          <div className="flex shrink-0 flex-wrap gap-1">
                            {reopened && <Badge tone="warning">Reopened</Badge>}
                            <Badge tone={isCancelled ? "danger" : req.status === "completed" ? "success" : "navy"}>
                              {req.status}
                            </Badge>
                          </div>
                        </div>

                        {!isCancelled && (
                          <div className="mt-3 grid grid-cols-5 gap-1">
                            {TIMELINE_STEPS.map((label, idx) => {
                              const reached = idx <= activeStep;
                              return (
                                <div key={label} className="flex flex-col items-center text-center">
                                  <div
                                    className={`flex h-5 w-5 items-center justify-center rounded-full border text-[10px] font-bold ${
                                      reached
                                        ? "border-gold-700 bg-navy-950 text-gold-300"
                                        : "border-line bg-white text-muted"
                                    }`}
                                  >
                                    {reached ? <Check className="h-3 w-3" /> : idx + 1}
                                  </div>
                                  <span className={`mt-1 text-[10px] ${reached ? "font-semibold" : "text-muted"}`}>
                                    {label}
                                  </span>
                                </div>
                              );
                            })}
                          </div>
                        )}

                        <div className="mt-3 flex flex-wrap gap-x-3 gap-y-1 text-xs opacity-75">
                          <span className="capitalize">{req.department.replace("_", " ")}</span>
                          {req.assigned_to_name && <span>Assignee: {req.assigned_to_name.split(" ")[0]}</span>}
                          <span>{formatHotelDateTime(req.created_at, hotelTz, locale)}</span>
                        </div>

                        {req.status === "open" && (
                          <div className="mt-3 border-t border-line pt-3">
                            <button
                              type="button"
                              disabled={busyTaskId === req.id}
                              onClick={() => void handleCancelRequest(req.id)}
                              className="inline-flex min-h-[44px] w-full items-center justify-center gap-1.5 rounded-xl border border-danger/40 bg-danger/10 px-3 text-xs font-semibold text-danger hover:bg-danger/20 disabled:opacity-50"
                            >
                              <XCircle className="h-4 w-4" /> Cancel request
                            </button>
                          </div>
                        )}

                        {req.verification === "pending" && (
                          <div className="mt-3 grid grid-cols-2 gap-2 border-t border-line pt-3">
                            <button
                              type="button"
                              disabled={busyTaskId === req.id}
                              onClick={() => void handleVerification(req.id, "confirm")}
                              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl bg-success px-3 text-xs font-semibold text-white"
                            >
                              <CheckCircle2 className="h-4 w-4" /> Yes, resolved
                            </button>
                            <button
                              type="button"
                              disabled={busyTaskId === req.id}
                              onClick={() => void handleVerification(req.id, "report-issue")}
                              className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl bg-danger px-3 text-xs font-semibold text-white"
                            >
                              <XCircle className="h-4 w-4" /> Not resolved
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

        {/* TAB 3: MY STAY */}
        {activeTab === "stay" && (
          <main className="flex-1 space-y-3.5 overflow-y-auto px-3.5 py-3">
            {!stayInfo ? (
              <Skeleton className="h-48 w-full rounded-2xl" />
            ) : (
              <>
                {/* Booking Summary Card */}
                <Card className={`space-y-3 p-4 ${cardSurface}`}>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-[11px] font-semibold uppercase tracking-wider text-gold-700">
                        Booking Summary
                      </div>
                      <h2 className="font-display text-xl font-semibold">
                        {stayInfo.room_type || (roomNumber ? `Room ${roomNumber}` : "Your Stay")}
                      </h2>
                      {stayInfo.booking_code && (
                        <div className="font-mono text-xs text-muted">{stayInfo.booking_code}</div>
                      )}
                    </div>
                    <Badge tone="gold">{stayInfo.stay_status.replace("_", " ")}</Badge>
                  </div>

                  <div className="grid grid-cols-2 gap-2 text-xs">
                    <div>
                      <div className="text-muted">Check-in</div>
                      <div className="font-medium">
                        {formatHotelDate(stayInfo.check_in, hotelTz, locale)} · {formatTime12h(stayInfo.check_in_time)}
                      </div>
                    </div>
                    <div>
                      <div className="text-muted">Check-out</div>
                      <div className="font-medium">
                        {formatHotelDate(stayInfo.check_out, hotelTz, locale)} · {formatTime12h(stayInfo.check_out_time)}
                      </div>
                    </div>
                    <div>
                      <div className="text-muted">Guests</div>
                      <div className="font-medium">
                        {stayInfo.adults} adults{stayInfo.children > 0 ? `, ${stayInfo.children} children` : ""}
                      </div>
                    </div>
                    <div>
                      <div className="text-muted">Payment</div>
                      <div className="font-medium">
                        Paid {stayInfo.balance.currency} {stayInfo.balance.amount_paid} · Due{" "}
                        {stayInfo.balance.balance_remaining}
                      </div>
                    </div>
                  </div>

                  {stayInfo.cancellation_policy_text && (
                    <div className="rounded-xl border border-gold-500/25 bg-sand/40 p-2.5 text-[11px] text-muted">
                      {stayInfo.free_cancellation_deadline && (
                        <div className="font-semibold text-ink">
                          Free cancel until: {formatHotelDateTime(stayInfo.free_cancellation_deadline, hotelTz, locale)}
                        </div>
                      )}
                      <div>{stayInfo.cancellation_policy_text}</div>
                    </div>
                  )}

                  {stayInfo.manage_token && (
                    <div className="grid grid-cols-2 gap-2 pt-1">
                      <a
                        href={`/b/${stayInfo.manage_token}`}
                        className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl border border-gold-500/45 px-3 text-xs font-semibold"
                      >
                        <ExternalLink className="h-3.5 w-3.5" /> Manage booking
                      </a>
                      <a
                        href={`${API_URL}/public/manage/${stayInfo.manage_token}/ics`}
                        className="inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl border border-gold-500/45 px-3 text-xs font-semibold"
                      >
                        <Calendar className="h-3.5 w-3.5" /> Add to calendar
                      </a>
                    </div>
                  )}
                </Card>

                {/* Phase-specific Stay Actions */}
                {phase === "pre_arrival" && (
                  <Card className={`space-y-3 p-4 ${cardSurface}`}>
                    <div className="text-xs font-semibold uppercase tracking-wider text-gold-700">
                      Pre-arrival Checklist
                    </div>
                    <label className="block text-xs">
                      <span className="text-muted">Estimated arrival time</span>
                      <input
                        type="time"
                        value={preArrival.arrival_time}
                        onChange={(e) => void savePreArrivalChecklist({ arrival_time: e.target.value })}
                        className="mt-1 min-h-[44px] w-full rounded-xl border border-line bg-ivory px-3 text-xs text-ink"
                      />
                    </label>
                    <label className="block text-xs">
                      <span className="text-muted">Special requests</span>
                      <input
                        type="text"
                        value={preArrival.special_requests}
                        onBlur={(e) => void savePreArrivalChecklist({ special_requests: e.target.value })}
                        onChange={(e) => setPreArrival({ ...preArrival, special_requests: e.target.value })}
                        placeholder="High floor, hypoallergenic pillows..."
                        className="mt-1 min-h-[44px] w-full rounded-xl border border-line bg-ivory px-3 text-xs text-ink"
                      />
                    </label>
                    <label className="flex min-h-[44px] items-center gap-2 text-xs">
                      <input
                        type="checkbox"
                        checked={preArrival.airport_pickup}
                        onChange={(e) => void savePreArrivalChecklist({ airport_pickup: e.target.checked })}
                      />
                      <span>Airport pickup requested</span>
                    </label>
                    <label className="flex min-h-[44px] items-center gap-2 text-xs">
                      <input
                        type="checkbox"
                        checked={preArrival.online_check_in}
                        onChange={(e) => void savePreArrivalChecklist({ online_check_in: e.target.checked })}
                      />
                      <span>Online check-in completed</span>
                    </label>
                    {savingPreArrival && <span className="text-[11px] text-muted">Saving...</span>}
                  </Card>
                )}

                {phase === "in_stay" && (
                  <Card className={`space-y-3 p-4 ${cardSurface}`}>
                    <div className="flex items-center justify-between text-xs">
                      <span>Room {roomNumber || "Assigned at desk"}</span>
                      <span>Check-out: {formatTime12h(stayInfo.check_out_time)}</span>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <Button
                        type="button"
                        disabled={checkingOut}
                        onClick={() => void handleGuestCheckout()}
                        className="min-h-[44px]"
                      >
                        {checkingOut ? "Checking out..." : "Check out"}
                      </Button>
                      <Button
                        type="button"
                        variant="secondary"
                        onClick={() => {
                          setActiveTab("chat");
                          void sendMessageText("Can I request a late check-out?");
                        }}
                        className="min-h-[44px]"
                      >
                        Late check-out
                      </Button>
                    </div>
                  </Card>
                )}

                {phase === "after_stay" && (
                  <Card className={`space-y-2 border-emerald-500/40 bg-emerald-500/10 p-4 ${cardSurface}`}>
                    <div className="font-display text-lg font-semibold">Thank you for staying!</div>
                    <p className="text-xs opacity-85">We hope you enjoyed your time at {hotelName}.</p>
                    {stayInfo.feedback_token && (
                      <a
                        href={`/f/${stayInfo.feedback_token}`}
                        className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl bg-gold-500 px-4 text-xs font-semibold text-navy-950"
                      >
                        Share your feedback <ExternalLink className="h-3.5 w-3.5" />
                      </a>
                    )}
                  </Card>
                )}

                {/* Hotel Card */}
                <Card className={`space-y-2.5 p-4 ${cardSurface}`}>
                  <div className="text-xs font-semibold uppercase tracking-wider text-gold-700">
                    {hotelName}
                  </div>
                  {stayInfo.hotel_address && (
                    <a
                      href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(
                        `${hotelName} ${stayInfo.hotel_address} ${stayInfo.hotel_city}`,
                      )}`}
                      target="_blank"
                      rel="noreferrer"
                      className="flex min-h-[44px] items-center gap-2 text-xs underline"
                    >
                      <MapPin className="h-4 w-4 shrink-0 text-gold-700" />
                      <span>{stayInfo.hotel_address}</span>
                    </a>
                  )}
                  {stayInfo.hotel_phone && (
                    <a href={`tel:${stayInfo.hotel_phone}`} className="flex min-h-[44px] items-center gap-2 text-xs underline">
                      <Phone className="h-4 w-4 shrink-0 text-gold-700" />
                      <span>{stayInfo.hotel_phone}</span>
                    </a>
                  )}
                  {stayInfo.info_entries.slice(0, 4).map((info) => (
                    <div key={info.id} className="border-t border-line/60 pt-2 text-xs">
                      <div className="font-semibold">{info.title}</div>
                      <div className="mt-0.5 opacity-80">{info.text}</div>
                    </div>
                  ))}
                </Card>
              </>
            )}
          </main>
        )}

        {/* TAB 4: DINING (only when tables module is on) */}
        {activeTab === "dining" && tablesEnabled && (
          <main className="flex-1 space-y-3 overflow-y-auto px-3.5 py-3">
            {!stayInfo || stayInfo.restaurants.length === 0 ? (
              <EmptyState
                title="No restaurants listed"
                description="Ask Tamam in Concierge for dining options or in-room dining."
              />
            ) : (
              stayInfo.restaurants.map((rest) => (
                <Card key={rest.id} className={`flex items-center justify-between gap-3 p-4 ${cardSurface}`}>
                  <div>
                    <div className="font-display text-lg font-semibold">{rest.name}</div>
                    <div className="text-xs text-muted">{rest.cuisine}</div>
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    className="min-h-[44px]"
                    onClick={() => {
                      setActiveTab("chat");
                      void sendMessageText(`I'd like to reserve a table at ${rest.name}.`);
                    }}
                  >
                    Reserve
                  </Button>
                </Card>
              ))
            )}
          </main>
        )}

        {/* Bottom Tab Bar */}
        <nav
          aria-label="Stay navigation"
          className="sticky bottom-0 z-30 grid shrink-0 border-t border-gold-500/25 bg-navy-950 pb-[env(safe-area-inset-bottom)] text-ivory"
          style={{ gridTemplateColumns: `repeat(${tablesEnabled ? 4 : 3}, minmax(0, 1fr))` }}
        >
          <button
            type="button"
            onClick={() => setActiveTab("chat")}
            className={`flex min-h-[52px] flex-col items-center justify-center gap-0.5 text-[11px] font-medium ${
              activeTab === "chat" ? "text-gold-300" : "text-ivory/70"
            }`}
          >
            <MessageSquare className="h-4 w-4" />
            <span>Concierge</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("requests")}
            className={`relative flex min-h-[52px] flex-col items-center justify-center gap-0.5 text-[11px] font-medium ${
              activeTab === "requests" ? "text-gold-300" : "text-ivory/70"
            }`}
          >
            <ClipboardList className="h-4 w-4" />
            <span>Requests</span>
            {openRequestsCount > 0 && (
              <span className="absolute right-4 top-1.5 rounded-full bg-gold-500 px-1.5 text-[10px] font-bold text-navy-950">
                {openRequestsCount}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("stay")}
            className={`flex min-h-[52px] flex-col items-center justify-center gap-0.5 text-[11px] font-medium ${
              activeTab === "stay" ? "text-gold-300" : "text-ivory/70"
            }`}
          >
            <Home className="h-4 w-4" />
            <span>My stay</span>
          </button>
          {tablesEnabled && (
            <button
              type="button"
              onClick={() => setActiveTab("dining")}
              className={`flex min-h-[52px] flex-col items-center justify-center gap-0.5 text-[11px] font-medium ${
                activeTab === "dining" ? "text-gold-300" : "text-ivory/70"
              }`}
            >
              <UtensilsCrossed className="h-4 w-4" />
              <span>Dining</span>
            </button>
          )}
        </nav>
      </div>
    </div>
  );
}
