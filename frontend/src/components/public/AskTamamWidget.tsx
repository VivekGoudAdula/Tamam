import { MessageSquare, Send, Sparkles, X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { API_URL } from "../../lib/api";

interface ChatTurn {
  role: "visitor" | "assistant";
  content: string;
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
    "Can I book a room?",
  ],
  ar: [
    "ما هو وقت الإفطار؟",
    "ما هي أنواع الغرف المتوفرة؟",
    "أخبرني عن المطاعم",
    "هل يمكنني حجز غرفة؟",
  ],
  hi: [
    "नाश्ते का समय क्या है?",
    "आपके पास कौन से रूम उपलब्ध हैं?",
    "रेस्तरां के बारे में बताएं",
    "क्या मैं कमरा बुक कर सकता हूँ?",
  ],
  ru: [
    "Во сколько подается завтрак?",
    "Какие типы номеров доступны?",
    "Расскажите о ресторанах",
    "Могу ли я забронировать номер?",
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

/**
 * Floating "Ask Tamam" read-only AI concierge widget for /h/:slug.
 */
export function AskTamamWidget({
  slug,
  hotelName,
  languages,
  onOpenLeadForm,
}: AskTamamWidgetProps) {
  const [open, setOpen] = useState(false);
  const [language, setLanguage] = useState<ConciergeLang>(() => detectBrowserLanguage(languages));
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [typing, setTyping] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [turns, typing, open]);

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
        show_lead_form?: boolean;
        budget_exhausted?: boolean;
      };
      setTurns((prev) => [
        ...prev,
        {
          role: "assistant",
          content: data.reply,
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

  return (
    <div className="fixed bottom-5 right-5 z-40">
      {open ? (
        <div
          role="dialog"
          aria-label="Ask Tamam AI assistant"
          className="flex h-[min(78vh,540px)] w-[min(calc(100vw-2rem),390px)] flex-col overflow-hidden rounded-2xl border border-gold-500/40 bg-navy-900 text-ivory shadow-royal-lg"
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
                  facilities, or tap Contact the team anytime.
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
            <div className="mb-2 flex items-center justify-between">
              <span className="text-[10px] text-slate-400">Read-only AI · Max 500 chars</span>
              <button
                type="button"
                onClick={onOpenLeadForm}
                className="text-[11px] font-medium text-gold-300 hover:underline"
              >
                Contact the team
              </button>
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
