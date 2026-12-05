import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useAuth } from "../context/AuthContext";
import { ApiError, apiRequest } from "../lib/api";
import type { TaskItem } from "../types/tasks";

interface ChatTaskChip {
  id: string;
  title: string;
}

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  tasks_created: ChatTaskChip[];
  channel?: "web" | "whatsapp";
  created_at: string;
}

interface WhatsAppStatus {
  linked: boolean;
  whatsapp_number: string | null;
  link_code: string;
  expires_at: string;
}

interface ChatPostResponse {
  reply: string;
  tasks_created: TaskItem[];
}

type ReplyLanguage = "en" | "ar" | "hi" | "ru";

const LANGUAGE_OPTIONS: { code: ReplyLanguage; label: string }[] = [
  { code: "en", label: "English" },
  { code: "ar", label: "العربية" },
  { code: "hi", label: "हिन्दी" },
  { code: "ru", label: "Русский" },
];

/**
 * Guest portal with Tamam AI chat UI and live request list below.
 */
export function GuestPage() {
  const { user, logout } = useAuth();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [replyLanguage, setReplyLanguage] = useState<ReplyLanguage>("en");
  const [waStatus, setWaStatus] = useState<WhatsAppStatus | null>(null);
  const [showWaPanel, setShowWaPanel] = useState(false);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [requests, setRequests] = useState<TaskItem[]>([]);
  const [busyTaskId, setBusyTaskId] = useState<string | null>(null);
  const chatEndRef = useRef<HTMLDivElement | null>(null);

  const loadChat = useCallback(async () => {
    try {
      const data = await apiRequest<ChatMessage[]>("/guest/chat");
      setMessages(data);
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

  const loadLanguage = useCallback(async () => {
    try {
      const data = await apiRequest<{ reply_language: ReplyLanguage }>("/guest/language");
      setReplyLanguage(data.reply_language);
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, []);

  const loadWhatsApp = useCallback(async () => {
    try {
      const data = await apiRequest<WhatsAppStatus>("/guest/whatsapp");
      setWaStatus(data);
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, []);

  useEffect(() => {
    void loadLanguage();
    void loadWhatsApp();
    void loadChat();
    void loadRequests();
    const timer = window.setInterval(() => {
      void loadWhatsApp();
      void loadChat();
      void loadRequests();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [loadLanguage, loadWhatsApp, loadChat, loadRequests]);

  async function handleRefreshLinkCode() {
    const res = await apiRequest<{ code: string; expires_at: string }>("/guest/whatsapp/link-code", {
      method: "POST",
    });
    setWaStatus((prev) =>
      prev ? { ...prev, link_code: res.code, expires_at: res.expires_at } : prev,
    );
  }

  async function handleLanguageChange(nextLanguage: ReplyLanguage) {
    setReplyLanguage(nextLanguage);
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
    try {
      await apiRequest(`/guest/requests/${taskId}/${action}`, {
        method: "POST",
        body: action === "report-issue" ? JSON.stringify({}) : undefined,
      });
      await loadChat();
      await loadRequests();
    } finally {
      setBusyTaskId(null);
    }
  }

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  async function handleSend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = input.trim();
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

  return (
    <main className="min-h-screen p-6">
      <div className="mx-auto max-w-2xl space-y-6">
        <header className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-900 p-5">
          <div>
            <div className="flex items-center gap-3">
              <h1 className="text-xl font-semibold tracking-tight text-white">Tamam</h1>
              <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium uppercase text-emerald-400">
                {user?.role}
              </span>
            </div>
            <p className="mt-1 text-sm text-slate-400">{user?.name} · Guest Concierge</p>
          </div>

          <button
            type="button"
            onClick={logout}
            className="rounded-lg bg-slate-800 px-4 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-700"
          >
            Log out
          </button>
        </header>

        <section className="flex flex-col rounded-xl border border-slate-800 bg-slate-900 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-white">Chat with Tamam</h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Ask for housekeeping, maintenance, dining, or front desk assistance.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={() => setShowWaPanel((prev) => !prev)}
                className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
              >
                <span>Link WhatsApp</span>
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                    waStatus?.linked
                      ? "bg-emerald-500/20 text-emerald-300"
                      : "bg-slate-800 text-slate-400"
                  }`}
                >
                  {waStatus?.linked ? "linked" : "unlinked"}
                </span>
              </button>

              <label className="flex items-center gap-2 text-xs text-slate-400">
                <span>Reply in</span>
                <select
                  value={replyLanguage}
                  onChange={(e) => void handleLanguageChange(e.target.value as ReplyLanguage)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white focus:border-emerald-500 focus:outline-none"
                >
                  {LANGUAGE_OPTIONS.map((opt) => (
                    <option key={opt.code} value={opt.code}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </div>

          {showWaPanel && waStatus && (
            <div className="mt-3 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs text-slate-300">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  {waStatus.linked ? (
                    <span className="text-emerald-300">
                      Linked number: <span className="font-mono">{waStatus.whatsapp_number}</span>
                    </span>
                  ) : (
                    <span>
                      Send{" "}
                      <code className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-emerald-300">
                        LINK {waStatus.link_code}
                      </code>{" "}
                      to the hotel&apos;s WhatsApp number (valid 15 minutes).
                    </span>
                  )}
                </div>
                {!waStatus.linked && (
                  <button
                    type="button"
                    onClick={() => void handleRefreshLinkCode()}
                    className="rounded border border-slate-700 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                  >
                    New code
                  </button>
                )}
              </div>
            </div>
          )}

          <div className="mt-4 max-h-80 min-h-[180px] space-y-3 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950/60 p-4">
            {messages.length === 0 && !sending ? (
              <p className="py-8 text-center text-xs text-slate-500">
                Say hello or tell us what you need for your room.
              </p>
            ) : (
              messages.map((msg) => {
                const isUser = msg.role === "user";
                return (
                  <div
                    key={msg.id}
                    className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}
                  >
                    <div
                      dir="auto"
                      className={`max-w-[85%] rounded-2xl px-3.5 py-2 text-sm ${
                        isUser
                          ? "bg-emerald-600 text-white"
                          : "border border-slate-800 bg-slate-900 text-slate-100"
                      }`}
                    >
                      {msg.content}
                    </div>
                    <span className="mt-1 text-[10px] text-slate-500">
                      {msg.channel === "whatsapp" ? "WhatsApp" : "web"}
                    </span>
                    {!isUser && msg.tasks_created && msg.tasks_created.length > 0 && (
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {msg.tasks_created.map((chip) => (
                          <span
                            key={chip.id}
                            className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300"
                          >
                            Request created: {chip.title}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })
            )}

            {sending && (
              <div className="flex items-start">
                <div className="rounded-2xl border border-slate-800 bg-slate-900 px-3.5 py-2 text-xs text-slate-400">
                  Tamam is typing...
                </div>
              </div>
            )}
            <div ref={chatEndRef} />
          </div>

          {chatError && (
            <p className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
              {chatError}
            </p>
          )}

          <form onSubmit={(e) => void handleSend(e)} className="mt-3 flex gap-2">
            <input
              type="text"
              required
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Message Tamam..."
              disabled={sending}
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none disabled:opacity-50"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-emerald-500 disabled:opacity-50"
            >
              Send
            </button>
          </form>
        </section>

        <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <h2 className="text-base font-semibold text-white">My requests</h2>
          {requests.length === 0 ? (
            <p className="mt-4 text-sm text-slate-400">No requests yet.</p>
          ) : (
            <ul className="mt-4 space-y-3">
              {requests.map((req) => (
                <li
                  key={req.id}
                  className="rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-sm"
                >
                  <div className="flex items-start justify-between gap-3">
                    <p className="font-medium text-slate-100">{req.title}</p>
                    <div className="flex shrink-0 items-center gap-1.5">
                      {req.verification === "confirmed" && (
                        <span className="rounded-full bg-emerald-500/20 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                          verified
                        </span>
                      )}
                      {req.verification === "reopened" && (
                        <span className="rounded-full bg-amber-500/20 px-2.5 py-0.5 text-[11px] font-medium text-amber-300">
                          reopened
                        </span>
                      )}
                      {req.verification === "unconfirmed" && (
                        <span className="rounded-full bg-slate-700 px-2.5 py-0.5 text-[11px] font-medium text-slate-300">
                          unconfirmed
                        </span>
                      )}
                      <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs font-medium capitalize text-emerald-400">
                        {req.status}
                      </span>
                    </div>
                  </div>
                  {req.description && req.description !== req.title && (
                    <p className="mt-1 text-xs text-slate-400">{req.description}</p>
                  )}
                  {(req.note_en || req.note) && (
                    <p className="mt-1 text-xs text-emerald-300">
                      Staff note: {req.note_en || req.note}
                    </p>
                  )}
                  <div className="mt-2 flex items-center gap-4 text-xs text-slate-400">
                    <span>Room {req.room ?? "—"}</span>
                    <span>{req.department}</span>
                    <span>{new Date(req.created_at).toLocaleString()}</span>
                  </div>
                  {req.verification === "pending" && (
                    <div className="mt-3 flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={busyTaskId === req.id}
                        onClick={() => void handleVerification(req.id, "confirm")}
                        className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                      >
                        Yes, resolved
                      </button>
                      <button
                        type="button"
                        disabled={busyTaskId === req.id}
                        onClick={() => void handleVerification(req.id, "report-issue")}
                        className="rounded-lg bg-rose-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-700 disabled:opacity-50"
                      >
                        Not resolved
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </main>
  );
}
