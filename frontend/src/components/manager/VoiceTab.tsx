import { ChevronDown, ChevronUp, Phone, RefreshCw, Send } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, EmptyState, Input, Toast } from "../ui";
import { apiRequest, ApiError } from "../../lib/api";

interface VoiceCallItem {
  id: string;
  call_id: string;
  caller_masked: string;
  verified: boolean;
  verification_method: string | null;
  room_number: string | null;
  language: string;
  status?: string;
  duration_seconds: number;
  turns: number;
  outcome: string;
  termination_reason?: string;
  tasks_created: { id: string; title: string }[];
  errors: string[];
  bolna_credits: number;
  time_to_first_audio_ms?: number | null;
  transcript: { role: string; text: string }[];
  started_at: string | null;
}

interface VoiceCallbackItem {
  id: string;
  status: string;
  phone_masked: string;
  language: string;
  topic: string;
  tasks_created: { id: string; title: string }[];
  summary: string;
  error_reason: string | null;
  created_at: string | null;
}

interface DoNotCallItem {
  id: string;
  phone_masked: string;
  reason: string;
  created_at: string | null;
}

interface VoiceCallsResponse {
  minutes_used: number;
  monthly_minutes_cap: number;
  calls: VoiceCallItem[];
  callbacks?: VoiceCallbackItem[];
  do_not_call?: DoNotCallItem[];
}

interface VoiceSettings {
  bolna_agent_id_en: string;
  bolna_agent_id_hi: string;
  dialed_number: string;
  enabled_languages: string[];
  allowed_countries: string[];
  transfer_number: string;
  after_hours_message: string;
  disclosure_text: string;
  recording_note: string;
  monthly_minutes_cap: number;
  min_wallet_balance: number;
  max_call_seconds: number;
  business_hours_start: string;
  business_hours_end: string;
}

interface VoiceOutboxItem {
  id: string;
  call_id: string;
  caller_masked: string;
  channel: string;
  link_url: string;
  summary: string;
  status: string;
  provider: string;
  created_at: string | null;
}

/**
 * Manager Voice & Calls tab: phone call logs & transcripts, monthly minutes cap, settings, and link outbox.
 */
export function VoiceTab() {
  const [subTab, setSubTab] = useState<"calls" | "callbacks" | "dnc" | "outbox" | "settings">("calls");
  const [callsData, setCallsData] = useState<VoiceCallsResponse | null>(null);
  const [outbox, setOutbox] = useState<VoiceOutboxItem[]>([]);
  const [settings, setSettings] = useState<VoiceSettings>({
    bolna_agent_id_en: "",
    bolna_agent_id_hi: "",
    dialed_number: "",
    enabled_languages: ["en", "hi"],
    allowed_countries: ["AE", "IN", "US", "GB"],
    transfer_number: "",
    after_hours_message: "",
    disclosure_text: "An AI assistant will call this number. The call may be transcribed. You can say stop at any time.",
    recording_note: "Audio is handled by the telephony provider; Tamam stores only redacted transcripts.",
    monthly_minutes_cap: 500,
    min_wallet_balance: 1.0,
    max_call_seconds: 240,
    business_hours_start: "08:00",
    business_hours_end: "21:00",
  });
  const [langsText, setLangsText] = useState("en, hi");
  const [countriesText, setCountriesText] = useState("AE, IN, US, GB");
  const [expandedCall, setExpandedCall] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [c, o, s] = await Promise.all([
        apiRequest<VoiceCallsResponse>("/manager/voice/calls"),
        apiRequest<VoiceOutboxItem[]>("/manager/voice/outbox"),
        apiRequest<VoiceSettings>("/manager/voice/settings"),
      ]);
      setCallsData(c);
      setOutbox(o);
      setSettings(s);
      setLangsText((s.enabled_languages || ["en", "hi"]).join(", "));
      setCountriesText((s.allowed_countries || ["AE", "IN", "US", "GB"]).join(", "));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load voice data");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function saveSettings() {
    setSaving(true);
    setError(null);
    try {
      const langs = langsText
        .split(",")
        .map((x) => x.trim().toLowerCase())
        .filter(Boolean);
      const countries = countriesText
        .split(",")
        .map((x) => x.trim().toUpperCase())
        .filter(Boolean);
      const updated = await apiRequest<VoiceSettings>("/manager/voice/settings", {
        method: "PUT",
        body: JSON.stringify({
          ...settings,
          enabled_languages: langs.length ? langs : ["en"],
          allowed_countries: countries.length ? countries : ["AE", "IN", "US", "GB"],
        }),
      });
      setSettings(updated);
      setLangsText(updated.enabled_languages.join(", "));
      setCountriesText((updated.allowed_countries || []).join(", "));
      setToast("Voice settings saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save settings");
    } finally {
      setSaving(false);
    }
  }

  async function markOutboxSent(id: string) {
    try {
      await apiRequest(`/manager/voice/outbox/${id}/mark-sent`, { method: "POST" });
      setToast("Outbox link marked as sent.");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update outbox");
    }
  }

  async function callGuestBack(callId: string) {
    try {
      await apiRequest(`/manager/voice/calls/${callId}/callback`, { method: "POST" });
      setToast("Outbound callback initiated.");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not place callback");
    }
  }

  const used = callsData?.minutes_used ?? 0;
  const cap = callsData?.monthly_minutes_cap ?? settings.monthly_minutes_cap;
  const pct = cap > 0 ? Math.min(100, Math.round((used / cap) * 100)) : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-3xl font-semibold text-navy-950">Voice & Calls</h2>
          <p className="mt-1 text-sm text-muted">
            Phone channel logs, monthly minutes cap, undelivered link outbox, and voice settings.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {(["calls", "callbacks", "dnc", "outbox", "settings"] as const).map((t) => (
            <Button
              key={t}
              size="sm"
              variant={subTab === t ? "primary" : "secondary"}
              onClick={() => setSubTab(t)}
            >
              {t === "calls"
                ? "Calls"
                : t === "callbacks"
                  ? `Callbacks (${callsData?.callbacks?.length ?? 0})`
                  : t === "dnc"
                    ? `Do-Not-Call (${callsData?.do_not_call?.length ?? 0})`
                    : t === "outbox"
                      ? `Outbox (${outbox.filter((x) => x.status === "queued_for_desk").length})`
                      : "Voice settings"}
            </Button>
          ))}
          <Button size="sm" variant="secondary" onClick={() => void loadAll()} disabled={loading}>
            <RefreshCw className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {toast && <Toast tone="success" message={toast} />}
      {error && (
        <div className="rounded-xl border border-danger/40 bg-danger/10 px-4 py-3 text-sm text-danger">
          {error}
        </div>
      )}

      <Card className="p-4">
        <div className="flex items-center justify-between gap-4">
          <div>
            <div className="text-xs font-medium uppercase tracking-wider text-muted">
              Monthly voice minutes
            </div>
            <div className="mt-1 text-2xl font-semibold text-navy-950">
              {used} / {cap} min
            </div>
          </div>
          <Badge tone={pct >= 90 ? "danger" : pct >= 70 ? "warning" : "gold"}>
            {pct >= 100 ? "Cap reached" : "Active"}
          </Badge>
        </div>
        <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-sand">
          <div
            className={`h-full rounded-full ${pct >= 90 ? "bg-danger" : "bg-gold-500"}`}
            style={{ width: `${pct}%` }}
          />
        </div>
      </Card>

      {subTab === "calls" && (
        <div className="space-y-3">
          {!callsData?.calls.length ? (
            <Card>
              <EmptyState
                title="No voice calls yet"
                description="Incoming calls mapped to this hotel's phone number will appear here."
              />
            </Card>
          ) : (
            callsData.calls.map((c) => {
              const isOpen = expandedCall === c.call_id;
              return (
                <Card key={c.id} className="p-4">
                  <button
                    type="button"
                    onClick={() => setExpandedCall(isOpen ? null : c.call_id)}
                    className="flex w-full items-center justify-between gap-3 text-left"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <Phone className="h-4 w-4 text-gold-500" />
                        <span className="font-mono text-xs font-semibold text-navy-950">
                          {c.caller_masked || "Unknown"}
                        </span>
                        <Badge tone={c.verified ? "success" : "neutral"}>
                          {c.verified ? `Verified${c.room_number ? ` · Rm ${c.room_number}` : ""}` : "Unverified"}
                        </Badge>
                        <Badge tone="gold">{c.language.toUpperCase()}</Badge>
                        <Badge tone={c.outcome === "emergency" ? "danger" : "navy"}>{c.outcome}</Badge>
                        {c.status && <Badge tone="neutral">{c.status}</Badge>}
                        <span className="text-xs text-muted">
                          {c.duration_seconds}s · {c.turns} turns · {c.bolna_credits.toFixed(2)} Bolna credits
                          {c.time_to_first_audio_ms ? ` · TTFA ${Math.round(c.time_to_first_audio_ms)}ms` : ""}
                        </span>
                      </div>
                      {c.termination_reason && (
                        <div className="mt-1 text-[11px] text-muted">
                          Termination: {c.termination_reason}
                        </div>
                      )}
                      {c.tasks_created.length > 0 && (
                        <div className="mt-1.5 flex flex-wrap gap-1">
                          {c.tasks_created.map((t) => (
                            <Badge key={t.id} tone="success">
                              Task: {t.title}
                            </Badge>
                          ))}
                        </div>
                      )}
                    </div>
                    <div className="flex items-center gap-2 text-xs text-muted">
                      <span>{c.started_at ? new Date(c.started_at).toLocaleString() : ""}</span>
                      {isOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                    </div>
                  </button>
                      {isOpen && (
                    <div className="mt-3 space-y-2 border-t border-line pt-3">
                      {["callback_requested", "callback_after_hours", "verification_failed"].includes(c.outcome) && (
                        <div className="flex justify-end">
                          <Button size="sm" onClick={() => void callGuestBack(c.call_id)}>
                            <Phone className="mr-1.5 h-3.5 w-3.5" /> Call guest back
                          </Button>
                        </div>
                      )}
                      {c.transcript.map((m, idx) => (
                        <div
                          key={idx}
                          className={`rounded-xl px-3 py-2 text-xs ${
                            m.role === "caller"
                              ? "border border-line bg-sand/40 text-ink"
                              : "border border-gold-500/25 bg-gold-500/10 text-ink"
                          }`}
                        >
                          <div className="mb-0.5 text-[10px] font-semibold uppercase text-muted">
                            {m.role === "caller" ? "Caller" : "Tamam (Voice)"}
                          </div>
                          <div>{m.text}</div>
                        </div>
                      ))}
                    </div>
                  )}
                </Card>
              );
            })
          )}
        </div>
      )}

      {subTab === "callbacks" && (
        <div className="space-y-3">
          {!callsData?.callbacks?.length ? (
            <Card>
              <EmptyState
                title="No callback requests yet"
                description="Guest-initiated phone callback requests will appear here with live status."
              />
            </Card>
          ) : (
            callsData.callbacks.map((cb) => (
              <Card key={cb.id} className="space-y-1.5 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-semibold text-navy-950">{cb.phone_masked}</span>
                    <Badge tone={cb.status === "completed" ? "success" : cb.status === "failed" ? "danger" : "gold"}>
                      {cb.status}
                    </Badge>
                    <Badge tone="neutral">{cb.language.toUpperCase()}</Badge>
                    <span className="text-xs text-muted">Topic: {cb.topic}</span>
                  </div>
                  <span className="text-xs text-muted">
                    {cb.created_at ? new Date(cb.created_at).toLocaleString() : ""}
                  </span>
                </div>
                {cb.summary && <p className="text-xs text-ink">{cb.summary}</p>}
                {cb.error_reason && <p className="text-xs text-danger">{cb.error_reason}</p>}
              </Card>
            ))
          )}
        </div>
      )}

      {subTab === "dnc" && (
        <div className="space-y-3">
          {!callsData?.do_not_call?.length ? (
            <Card>
              <EmptyState
                title="Do-not-call list is empty"
                description="Numbers where callers say stop appear here and are blocked from future callbacks."
              />
            </Card>
          ) : (
            callsData.do_not_call.map((d) => (
              <Card key={d.id} className="flex items-center justify-between gap-3 p-4">
                <div>
                  <div className="font-mono text-xs font-semibold text-navy-950">{d.phone_masked}</div>
                  <div className="text-xs text-muted">{d.reason}</div>
                </div>
                <span className="text-xs text-muted">
                  {d.created_at ? new Date(d.created_at).toLocaleString() : ""}
                </span>
              </Card>
            ))
          )}
        </div>
      )}

      {subTab === "outbox" && (
        <div className="space-y-3">
          {outbox.length === 0 ? (
            <Card>
              <EmptyState
                title="Outbox is empty"
                description="Links queued when SMS/email providers are unconfigured appear here for manual sending."
              />
            </Card>
          ) : (
            outbox.map((item) => (
              <Card key={item.id} className="flex flex-wrap items-center justify-between gap-3 p-4">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-semibold text-navy-950">
                      {item.caller_masked}
                    </span>
                    <Badge tone={item.status === "queued_for_desk" ? "warning" : "success"}>
                      {item.status}
                    </Badge>
                    <Badge tone="neutral">{item.channel}</Badge>
                  </div>
                  <div className="text-xs text-ink">{item.summary}</div>
                  <div className="truncate font-mono text-[11px] text-muted">{item.link_url}</div>
                </div>
                {item.status === "queued_for_desk" && (
                  <Button size="sm" onClick={() => void markOutboxSent(item.id)}>
                    <Send className="mr-1.5 h-3.5 w-3.5" /> Mark sent
                  </Button>
                )}
              </Card>
            ))
          )}
        </div>
      )}

      {subTab === "settings" && (
        <div className="space-y-4">
          <Card className="space-y-4 p-5">
            <div className="grid gap-4 sm:grid-cols-2">
              <Input
                label="English Voice Agent ID"
                value={settings.bolna_agent_id_en}
                onChange={(e) => setSettings((p) => ({ ...p, bolna_agent_id_en: e.target.value }))}
                placeholder="English agent UUID"
              />
              <Input
                label="Hindi Voice Agent ID"
                value={settings.bolna_agent_id_hi}
                onChange={(e) => setSettings((p) => ({ ...p, bolna_agent_id_hi: e.target.value }))}
                placeholder="Hindi agent UUID"
              />
              <Input
                label="Outbound caller ID number"
                value={settings.dialed_number}
                onChange={(e) => setSettings((p) => ({ ...p, dialed_number: e.target.value }))}
                placeholder="+97145550100"
              />
              <Input
                label="Allowed destination countries (ISO codes)"
                value={countriesText}
                onChange={(e) => setCountriesText(e.target.value)}
                placeholder="AE, IN, US, GB"
              />
            <Input
              label="Front-desk transfer number"
              value={settings.transfer_number}
              onChange={(e) => setSettings((p) => ({ ...p, transfer_number: e.target.value }))}
              placeholder="+97145550199"
            />
            <Input
              label="Enabled voice languages (comma-separated)"
              value={langsText}
              onChange={(e) => setLangsText(e.target.value)}
              placeholder="en, ar, hi, ru"
            />
            <Input
              label="Monthly minutes cap"
              type="number"
              min={10}
              max={50000}
              value={settings.monthly_minutes_cap}
              onChange={(e) =>
                setSettings((p) => ({ ...p, monthly_minutes_cap: Number(e.target.value) || 500 }))
              }
            />
            <Input
              label="Business hours start (HH:MM)"
              value={settings.business_hours_start}
              onChange={(e) => setSettings((p) => ({ ...p, business_hours_start: e.target.value }))}
            />
            <Input
              label="Business hours end (HH:MM)"
              value={settings.business_hours_end}
              onChange={(e) => setSettings((p) => ({ ...p, business_hours_end: e.target.value }))}
            />
          </div>
          <Input
            label="First-turn disclosure text ({hotel} placeholder supported)"
            value={settings.disclosure_text}
            onChange={(e) => setSettings((p) => ({ ...p, disclosure_text: e.target.value }))}
          />
          <Input
            label="After-hours message"
            value={settings.after_hours_message}
            onChange={(e) => setSettings((p) => ({ ...p, after_hours_message: e.target.value }))}
          />
          <Input
            label="Recording note"
            value={settings.recording_note}
            onChange={(e) => setSettings((p) => ({ ...p, recording_note: e.target.value }))}
          />
          <div className="flex justify-end">
            <Button onClick={() => void saveSettings()} disabled={saving}>
              {saving ? "Saving..." : "Save voice settings"}
            </Button>
          </div>
        </Card>
        </div>
      )}
    </div>
  );
}
