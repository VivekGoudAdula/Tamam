import { ChevronDown, ChevronUp, MessageSquare, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, EmptyState } from "../ui";
import { ApiError, apiRequest } from "../../lib/api";

interface ConciergeSession {
  session_id: string;
  language: string;
  last_error_type?: string | null;
  message_count: number;
  preview: string;
  updated_at: string | null;
  messages: { role: string; content: string; error_type?: string | null; created_at: string | null }[];
}

interface ConciergeFunnel {
  days: number;
  conversations: number;
  proposals: number;
  holds: number;
  paid: number;
  conversion_rate: number;
  top_dropoff: string;
  assisted_revenue: number;
  currency: string;
}

interface ConciergeOverview {
  today_calls: number;
  daily_budget: number;
  funnel?: ConciergeFunnel;
  sessions: ConciergeSession[];
}

/**
 * Manager read-only Ask Tamam concierge conversation log and daily AI budget monitor.
 */
export function ConciergeTab() {
  const [days, setDays] = useState<7 | 30>(7);
  const [data, setData] = useState<ConciergeOverview | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await apiRequest<ConciergeOverview>(`/manager/concierge?days=${days}`);
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load concierge overview");
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => {
    void load();
  }, [load]);

  const pct = data ? Math.min(100, Math.round((data.today_calls / Math.max(1, data.daily_budget)) * 100)) : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-3xl font-semibold text-navy-950">Concierge</h1>
          <p className="mt-1 text-sm text-muted">
            Read-only Ask Tamam visitor conversations (retained 7 days) and today&apos;s AI usage.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {([7, 30] as const).map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => setDays(d)}
              className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                days === d
                  ? "bg-gold-500 text-navy-950"
                  : "border border-line text-muted hover:text-ink"
              }`}
            >
              {d}d
            </button>
          ))}
          <Button size="sm" variant="secondary" onClick={() => void load()}>
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Refresh</span>
          </Button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-danger/30 bg-danger/10 px-4 py-3 text-sm text-danger">
          {error}
        </div>
      )}

      {data?.funnel && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Card className="p-4">
            <div className="text-[11px] uppercase tracking-wider text-muted">
              Funnel ({data.funnel.days}d)
            </div>
            <div className="mt-1 font-mono text-sm font-semibold text-navy-950">
              {data.funnel.conversations} conv → {data.funnel.proposals} prop → {data.funnel.holds} hold → {data.funnel.paid} paid
            </div>
          </Card>
          <Card className="p-4">
            <div className="text-[11px] uppercase tracking-wider text-muted">Conversion rate</div>
            <div className="mt-1 font-mono text-2xl font-semibold text-navy-950">
              {data.funnel.conversion_rate}%
            </div>
          </Card>
          <Card className="p-4">
            <div className="text-[11px] uppercase tracking-wider text-muted">Top drop-off</div>
            <div className="mt-1 text-sm font-semibold text-navy-950">
              {data.funnel.top_dropoff}
            </div>
          </Card>
          <Card className="p-4">
            <div className="text-[11px] uppercase tracking-wider text-muted">Assisted revenue</div>
            <div className="mt-1 font-mono text-2xl font-semibold text-navy-950">
              {data.funnel.currency} {data.funnel.assisted_revenue.toLocaleString()}
            </div>
          </Card>
        </div>
      )}

      {data && (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-xs font-medium text-muted">Today&apos;s AI calls vs daily budget</div>
              <div className="mt-1 font-mono text-2xl font-semibold text-navy-950">
                {data.today_calls} / {data.daily_budget}{" "}
                <span className="text-xs font-normal text-muted">calls ({pct}%)</span>
              </div>
            </div>
            <Badge tone={pct >= 90 ? "danger" : pct >= 70 ? "warning" : "gold"}>
              {pct >= 100 ? "Budget reached" : "Active"}
            </Badge>
          </div>
          <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-sand">
            <div
              className={`h-full rounded-full transition-all ${
                pct >= 90 ? "bg-danger" : "bg-gold-500"
              }`}
              style={{ width: `${pct}%` }}
            />
          </div>
        </Card>
      )}

      {loading ? (
        <Card>Loading conversations...</Card>
      ) : !data?.sessions.length ? (
        <Card>
          <EmptyState
            title="No concierge conversations yet"
            description="Visitor chats on your public hotel page will appear here."
          />
        </Card>
      ) : (
        <div className="space-y-3">
          {data.sessions.map((sess) => {
            const isOpen = expanded === sess.session_id;
            return (
              <Card key={sess.session_id} className="p-4">
                <button
                  type="button"
                  onClick={() => setExpanded(isOpen ? null : sess.session_id)}
                  className="flex w-full items-center justify-between gap-3 text-left"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <MessageSquare className="h-4 w-4 text-gold-500" />
                      <span className="font-mono text-xs text-muted">{sess.session_id}</span>
                      <Badge tone="gold">{sess.language.toUpperCase()}</Badge>
                      <Badge tone="neutral">{sess.message_count} msgs</Badge>
                      {sess.last_error_type && (
                        <Badge tone="danger">error: {sess.last_error_type}</Badge>
                      )}
                    </div>
                    <p className="mt-1 truncate text-sm text-ink">{sess.preview || "—"}</p>
                  </div>
                  <div className="flex items-center gap-2 text-xs text-muted">
                    <span>{sess.updated_at ? new Date(sess.updated_at).toLocaleString() : ""}</span>
                    {isOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                  </div>
                </button>

                {isOpen && (
                  <div className="mt-4 space-y-2 border-t border-line pt-3">
                    {sess.messages.map((m, idx) => (
                      <div
                        key={idx}
                        className={`rounded-xl px-3 py-2 text-xs ${
                          m.role === "visitor"
                            ? "border border-line bg-sand/40 text-ink"
                            : "border border-gold-500/25 bg-gold-500/10 text-ink"
                        }`}
                      >
                        <div className="mb-0.5 flex items-center justify-between font-semibold uppercase tracking-wide text-[10px] text-muted">
                          <span>{m.role === "visitor" ? "Visitor" : "Ask Tamam (AI)"}</span>
                          {m.error_type && (
                            <span className="text-danger">{m.error_type}</span>
                          )}
                        </div>
                        <div className="whitespace-pre-wrap">{m.content}</div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
