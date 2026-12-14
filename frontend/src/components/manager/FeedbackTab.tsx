import { Eye, RefreshCw, Save, Star } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Input, Modal, Select } from "../ui";
import { apiRequest } from "../../lib/api";

interface FeedbackItem {
  id: string;
  booking_code: string;
  room_number: string;
  guest_name: string;
  guest_email: string;
  guest_phone: string;
  overall_rating: number;
  room_cleanliness?: number | null;
  staff_service?: number | null;
  dining?: number | null;
  value?: number | null;
  requests_handled?: number | null;
  comment: string;
  contact_requested: boolean;
  analysis: { topics: string[]; sentiment: string; summary: string };
  handled: boolean;
  internal_note: string;
  submitted_at: string | null;
}

interface FeedbackKpis {
  average_rating: number | null;
  submitted_count: number;
  total_requests: number;
  response_rate_pct: number;
  recovery_tasks_open: number;
  top_topics: { topic: string; count: number }[];
}

interface FeedbackSettings {
  auto_checkout_grace_hours: number;
  feedback_delay_hours: number;
  feedback_review_url: string;
  feedback_reminders_enabled: boolean;
}

interface FeedbackDetail {
  feedback: FeedbackItem;
  timeline: {
    tasks: {
      id: string;
      title: string;
      department: string;
      status: string;
      assigned_to_name?: string | null;
      ack_minutes?: number | null;
      complete_minutes?: number | null;
      reopen_count: number;
    }[];
    approvals: { id: string; action_type: string; status: string; summary: string }[];
  };
}

/**
 * Manager Feedback & Checkout Settings tab with KPIs, filters, service timeline, and audited Reveal.
 */
export function FeedbackTab() {
  const [kpis, setKpis] = useState<FeedbackKpis | null>(null);
  const [items, setItems] = useState<FeedbackItem[]>([]);
  const [ratingFilter, setRatingFilter] = useState("");
  const [topicFilter, setTopicFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [loading, setLoading] = useState(true);

  const [detail, setDetail] = useState<FeedbackDetail | null>(null);
  const [revealed, setRevealed] = useState<{ guest_email: string; guest_phone: string } | null>(null);
  const [noteText, setNoteText] = useState("");
  const [savingHandle, setSavingHandle] = useState(false);

  const [settings, setSettings] = useState<FeedbackSettings>({
    auto_checkout_grace_hours: 3,
    feedback_delay_hours: 2,
    feedback_review_url: "",
    feedback_reminders_enabled: true,
  });
  const [savingSettings, setSavingSettings] = useState(false);
  const [settingsMsg, setSettingsMsg] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const qs = new URLSearchParams();
      if (ratingFilter) qs.set("rating", ratingFilter);
      if (topicFilter) qs.set("topic", topicFilter);
      if (dateFrom) qs.set("date_from", dateFrom);
      if (dateTo) qs.set("date_to", dateTo);
      const [listRes, cfgRes] = await Promise.all([
        apiRequest<{ kpis: FeedbackKpis; items: FeedbackItem[] }>(`/manager/feedback?${qs.toString()}`),
        apiRequest<FeedbackSettings>("/manager/feedback-settings"),
      ]);
      setKpis(listRes.kpis);
      setItems(listRes.items);
      setSettings(cfgRes);
    } finally {
      setLoading(false);
    }
  }, [ratingFilter, topicFilter, dateFrom, dateTo]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function openDetail(id: string) {
    setRevealed(null);
    const res = await apiRequest<FeedbackDetail>(`/manager/feedback/${id}`);
    setDetail(res);
    setNoteText(res.feedback.internal_note || "");
  }

  async function handleReveal(id: string) {
    const res = await apiRequest<{ guest_email: string; guest_phone: string }>(
      `/manager/feedback/${id}/reveal`,
      { method: "POST" },
    );
    setRevealed(res);
  }

  async function handleMarkHandled() {
    if (!detail) return;
    setSavingHandle(true);
    try {
      await apiRequest(`/manager/feedback/${detail.feedback.id}/handle`, {
        method: "POST",
        body: JSON.stringify({ internal_note: noteText }),
      });
      await openDetail(detail.feedback.id);
      await loadAll();
    } finally {
      setSavingHandle(false);
    }
  }

  async function saveSettings(e: React.FormEvent) {
    e.preventDefault();
    setSavingSettings(true);
    setSettingsMsg("");
    try {
      const saved = await apiRequest<FeedbackSettings>("/manager/feedback-settings", {
        method: "PUT",
        body: JSON.stringify(settings),
      });
      setSettings(saved);
      setSettingsMsg("Settings saved.");
    } finally {
      setSavingSettings(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-serif text-2xl font-semibold text-ink">Guest Feedback & Recovery</h2>
          <p className="text-sm text-muted">
            Post-checkout ratings, AI topic summaries, stay service timelines, and checkout settings.
          </p>
        </div>
        <Button size="sm" variant="secondary" onClick={() => void loadAll()}>
          <RefreshCw className="h-4 w-4" />
        </Button>
      </div>

      {/* KPI Cards */}
      {kpis && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Card className="p-4">
            <div className="text-xs text-muted">Average rating</div>
            <div className="mt-1 flex items-center gap-1.5 font-mono text-2xl font-semibold text-navy-950">
              <Star className="h-5 w-5 fill-gold-500 text-gold-500" />
              <span>{kpis.average_rating ?? "—"}</span>
            </div>
          </Card>
          <Card className="p-4">
            <div className="text-xs text-muted">Response rate</div>
            <div className="mt-1 font-mono text-2xl font-semibold text-navy-950">
              {kpis.response_rate_pct}%
            </div>
            <div className="text-[11px] text-muted">
              {kpis.submitted_count} / {kpis.total_requests} stays
            </div>
          </Card>
          <Card className="p-4">
            <div className="text-xs text-muted">Open recovery tasks</div>
            <div className="mt-1 font-mono text-2xl font-semibold text-navy-950">
              {kpis.recovery_tasks_open}
            </div>
          </Card>
          <Card className="p-4">
            <div className="text-xs text-muted">Top topics</div>
            <div className="mt-1.5 flex flex-wrap gap-1">
              {kpis.top_topics.length === 0 ? (
                <span className="text-xs text-muted">No topics yet</span>
              ) : (
                kpis.top_topics.map((t) => (
                  <Badge key={t.topic} tone="gold">
                    {t.topic} ({t.count})
                  </Badge>
                ))
              )}
            </div>
          </Card>
        </div>
      )}

      {/* Filters */}
      <div className="flex flex-wrap gap-3">
        <Select value={ratingFilter} onChange={(e) => setRatingFilter(e.target.value)} className="w-36">
          <option value="">All ratings</option>
          {[5, 4, 3, 2, 1].map((r) => (
            <option key={r} value={String(r)}>
              {r} stars
            </option>
          ))}
        </Select>
        <Select value={topicFilter} onChange={(e) => setTopicFilter(e.target.value)} className="w-44">
          <option value="">All topics</option>
          {["cleanliness", "noise", "staff", "food", "price", "facilities", "service speed", "other"].map(
            (t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ),
          )}
        </Select>
        <Input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="w-40" />
        <Input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="w-40" />
      </div>

      {/* Feedback List */}
      <Card className="overflow-x-auto p-4">
        {loading ? (
          <p className="py-6 text-center text-sm text-muted">Loading feedback...</p>
        ) : items.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted">No feedback submitted yet.</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line text-xs uppercase text-muted">
              <tr>
                <th className="py-2 pr-3">Rating</th>
                <th className="py-2 pr-3">Guest / Room</th>
                <th className="py-2 pr-3">Topics & Summary</th>
                <th className="py-2 pr-3">Status</th>
                <th className="py-2 text-right">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/60">
              {items.map((fb) => (
                <tr key={fb.id}>
                  <td className="py-2.5 pr-3 font-mono font-semibold text-navy-950">
                    {fb.overall_rating}/5
                  </td>
                  <td className="py-2.5 pr-3">
                    <div className="font-medium text-ink">{fb.guest_name}</div>
                    <div className="text-xs text-muted">
                      Room {fb.room_number} · {fb.guest_email}
                    </div>
                  </td>
                  <td className="py-2.5 pr-3">
                    <div className="flex flex-wrap gap-1">
                      {(fb.analysis?.topics || []).map((t) => (
                        <Badge key={t} tone="neutral">
                          {t}
                        </Badge>
                      ))}
                    </div>
                    <div className="mt-1 text-xs text-muted">
                      {fb.analysis?.summary || fb.comment || "—"}
                    </div>
                  </td>
                  <td className="py-2.5 pr-3">
                    {fb.handled ? (
                      <Badge tone="success">Handled</Badge>
                    ) : fb.contact_requested ? (
                      <Badge tone="danger">Contact requested</Badge>
                    ) : (
                      <Badge tone="neutral">Submitted</Badge>
                    )}
                  </td>
                  <td className="py-2.5 text-right">
                    <Button size="sm" variant="secondary" onClick={() => void openDetail(fb.id)}>
                      Timeline
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      {/* Checkout & Feedback Settings */}
      <Card className="p-5">
        <h3 className="font-serif text-lg font-semibold text-ink">Checkout & Feedback Settings</h3>
        <form onSubmit={(e) => void saveSettings(e)} className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Input
            label="Auto-checkout grace (hours)"
            type="number"
            min={0}
            max={24}
            value={String(settings.auto_checkout_grace_hours)}
            onChange={(e) =>
              setSettings({ ...settings, auto_checkout_grace_hours: Number(e.target.value) || 0 })
            }
          />
          <Input
            label="Feedback email delay (hours)"
            type="number"
            min={0}
            max={72}
            value={String(settings.feedback_delay_hours)}
            onChange={(e) =>
              setSettings({ ...settings, feedback_delay_hours: Number(e.target.value) || 0 })
            }
          />
          <Input
            label="Share-your-review URL (optional)"
            value={settings.feedback_review_url}
            onChange={(e) => setSettings({ ...settings, feedback_review_url: e.target.value })}
            placeholder="https://g.page/r/..."
          />
          <div className="flex items-end gap-3">
            <label className="flex items-center gap-2 text-xs text-ink">
              <input
                type="checkbox"
                checked={settings.feedback_reminders_enabled}
                onChange={(e) =>
                  setSettings({ ...settings, feedback_reminders_enabled: e.target.checked })
                }
              />
              <span>3-day reminders</span>
            </label>
            <Button type="submit" size="sm" disabled={savingSettings}>
              <Save className="mr-1 h-3.5 w-3.5" />
              {savingSettings ? "Saving..." : "Save"}
            </Button>
          </div>
        </form>
        {settingsMsg && <p className="mt-2 text-xs text-success">{settingsMsg}</p>}
      </Card>

      {/* Detail + Stay Service Timeline Modal */}
      <Modal
        open={Boolean(detail)}
        onClose={() => setDetail(null)}
        title={detail ? `Stay Feedback · Room ${detail.feedback.room_number}` : ""}
      >
        {detail && (
          <div className="space-y-4 text-xs">
            <div className="rounded-xl border border-gold-500/30 bg-navy-950 p-3 text-ivory">
              <div className="flex items-center justify-between">
                <span className="font-semibold">
                  {detail.feedback.guest_name} · {detail.feedback.overall_rating}/5
                </span>
                <Button size="sm" variant="secondary" onClick={() => void handleReveal(detail.feedback.id)}>
                  <Eye className="mr-1 h-3.5 w-3.5" /> Reveal contact
                </Button>
              </div>
              <div className="mt-1 text-slate-300">
                {revealed
                  ? `${revealed.guest_email || "—"} · ${revealed.guest_phone || "—"}`
                  : `${detail.feedback.guest_email || "—"} · ${detail.feedback.guest_phone || "—"}`}
              </div>
              {detail.feedback.comment && (
                <p className="mt-2 whitespace-pre-wrap text-slate-200">{detail.feedback.comment}</p>
              )}
            </div>

            <div>
              <div className="mb-1.5 font-semibold uppercase text-gold-300">Stay Service Timeline</div>
              {detail.timeline.tasks.length === 0 ? (
                <p className="text-slate-400">No service tasks recorded for this stay.</p>
              ) : (
                <div className="max-h-44 space-y-1.5 overflow-y-auto">
                  {detail.timeline.tasks.map((t) => (
                    <div
                      key={t.id}
                      className="flex items-center justify-between rounded-lg border border-gold-500/20 bg-navy-950 px-2.5 py-1.5 text-ivory"
                    >
                      <div>
                        <span className="font-medium">{t.title}</span>{" "}
                        <span className="text-slate-400">
                          ({t.department}
                          {t.assigned_to_name ? ` · ${t.assigned_to_name}` : ""})
                        </span>
                      </div>
                      <span className="font-mono text-[11px] text-gold-300">
                        {t.status}
                        {t.ack_minutes !== null && t.ack_minutes !== undefined ? ` · ack ${t.ack_minutes}m` : ""}
                        {t.complete_minutes !== null && t.complete_minutes !== undefined
                          ? ` · done ${t.complete_minutes}m`
                          : ""}
                        {t.reopen_count > 0 ? ` · reopened ${t.reopen_count}x` : ""}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="space-y-2 border-t border-gold-500/20 pt-3">
              <Input
                label="Internal note"
                tone="dark"
                value={noteText}
                onChange={(e) => setNoteText(e.target.value)}
                placeholder="Notes on follow-up..."
              />
              <div className="flex justify-end gap-2">
                <Button size="sm" variant="secondary" onClick={() => setDetail(null)}>
                  Close
                </Button>
                <Button size="sm" disabled={savingHandle} onClick={() => void handleMarkHandled()}>
                  {savingHandle ? "Saving..." : "Mark handled"}
                </Button>
              </div>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
