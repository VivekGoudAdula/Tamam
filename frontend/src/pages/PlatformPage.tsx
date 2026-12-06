import {
  Activity,
  Building2,
  Check,
  Copy,
  Cpu,
  ExternalLink,
  FileSearch,
  KeyRound,
  LogOut,
  Plus,
  RefreshCw,
  Shield,
  UserCheck,
  UserX,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Input,
  Modal,
  Select,
  Skeleton,
  Table,
  Toast,
} from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { ApiError, apiRequest } from "../lib/api";

type PlatformTab = "overview" | "hotels" | "usage" | "audit";

interface HotelRow {
  id: string;
  name: string;
  slug: string;
  city: string;
  country?: string;
  timezone?: string;
  currency?: string;
  status: "active" | "suspended";
  managers?: number;
  staff?: number;
  rooms?: number;
  tasks_30d?: number;
  median_ack_min?: number | null;
  last_activity?: string | null;
}

interface PlatformOverview {
  counts: {
    hotels_active: number;
    hotels_suspended: number;
    managers: number;
    staff: number;
    rooms: number;
    stays: number;
    tasks_30d: number;
    agent_runs_30d: number;
    approvals: number;
    emergencies: number;
    llm_calls_month: number;
    llm_tokens_month: number;
  };
  hotels: HotelRow[];
}

interface HotelDetail {
  hotel: HotelRow;
  stats: { rooms: number; staff: number; stays: number; tasks: number; emergencies: number };
  managers: {
    id: string;
    name: string;
    email: string;
    active: boolean;
    must_change_password: boolean;
  }[];
  usage: {
    llm_calls: number;
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
  };
}

interface UsageResponse {
  total_calls: number;
  total_tokens: number;
  by_hotel: {
    hotel_id: string;
    hotel_name: string;
    llm_calls: number;
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
  }[];
  daily: {
    hotel_id: string;
    hotel_name: string;
    date: string;
    llm_calls: number;
    total_tokens: number;
  }[];
}

interface PlatformAuditItem {
  id: string;
  timestamp: string | null;
  actor_email: string;
  action: string;
  target_hotel_id: string | null;
  note: string | null;
}

/**
 * Super Admin platform portal (/platform) for multi-tenant hotel, manager, usage, and audit management.
 */
export function PlatformPage() {
  const { user, logout, switchSessionToken } = useAuth();
  const navigate = useNavigate();

  const [tab, setTab] = useState<PlatformTab>("overview");
  const [overview, setOverview] = useState<PlatformOverview | null>(null);
  const [hotels, setHotels] = useState<HotelRow[]>([]);
  const [usage, setUsage] = useState<UsageResponse | null>(null);
  const [audit, setAudit] = useState<{ total: number; items: PlatformAuditItem[] } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [hotelName, setHotelName] = useState("");
  const [creatingHotel, setCreatingHotel] = useState(false);

  const [detail, setDetail] = useState<HotelDetail | null>(null);
  const [mgrName, setMgrName] = useState("");
  const [mgrEmail, setMgrEmail] = useState("");
  const [mgrAccessMode, setMgrAccessMode] = useState<"temp_password" | "invite_link">(
    "temp_password",
  );
  const [addingMgr, setAddingMgr] = useState(false);
  const [credBanner, setCredBanner] = useState<{ title: string; value: string } | null>(null);
  const [copied, setCopied] = useState(false);

  const loadAll = useCallback(async () => {
    setError(null);
    try {
      const [ov, hs, us, au] = await Promise.all([
        apiRequest<PlatformOverview>("/platform/overview"),
        apiRequest<HotelRow[]>("/platform/hotels"),
        apiRequest<UsageResponse>("/platform/usage"),
        apiRequest<{ total: number; items: PlatformAuditItem[] }>("/platform/audit"),
      ]);
      setOverview(ov);
      setHotels(hs);
      setUsage(us);
      setAudit(au);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load platform data");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function openHotelDetail(hotelId: string) {
    try {
      const res = await apiRequest<HotelDetail>(`/platform/hotels/${hotelId}`);
      setDetail(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load hotel details");
    }
  }

  async function handleCreateHotel(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setCreatingHotel(true);
    setError(null);
    try {
      await apiRequest("/platform/hotels", {
        method: "POST",
        body: JSON.stringify({
          name: hotelName.trim(),
        }),
      });
      setCreateOpen(false);
      setHotelName("");
      setToast("Hotel created.");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create hotel");
    } finally {
      setCreatingHotel(false);
    }
  }

  async function handleHotelStatus(hotel: HotelRow) {
    setError(null);
    try {
      const action = hotel.status === "active" ? "suspend" : "reactivate";
      await apiRequest(`/platform/hotels/${hotel.id}/${action}`, { method: "POST" });
      setToast(`${hotel.name} ${action === "suspend" ? "suspended" : "reactivated"}.`);
      await loadAll();
      if (detail?.hotel.id === hotel.id) {
        await openHotelDetail(hotel.id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update hotel status");
    }
  }

  async function handleAddManager(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!detail) return;
    setAddingMgr(true);
    setError(null);
    try {
      const res = await apiRequest<{
        name: string;
        temp_password?: string | null;
        invite_path?: string | null;
      }>(`/platform/hotels/${detail.hotel.id}/managers`, {
        method: "POST",
        body: JSON.stringify({
          name: mgrName.trim(),
          email: mgrEmail.trim(),
          access_mode: mgrAccessMode,
        }),
      });
      setMgrName("");
      setMgrEmail("");
      if (res.temp_password) {
        setCredBanner({
          title: `Temporary password for ${res.name} (forced change at login)`,
          value: res.temp_password,
        });
      } else if (res.invite_path) {
        setCredBanner({
          title: `Invite link for ${res.name}`,
          value: `${window.location.origin}${res.invite_path}`,
        });
      }
      await openHotelDetail(detail.hotel.id);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add manager");
    } finally {
      setAddingMgr(false);
    }
  }

  async function handleManagerAction(
    hotelId: string,
    managerId: string,
    action: "deactivate" | "reactivate" | "reset-password",
  ) {
    setError(null);
    try {
      const res = await apiRequest<{ temp_password?: string }>(
        `/platform/hotels/${hotelId}/managers/${managerId}/${action}`,
        { method: "POST" },
      );
      if (res.temp_password) {
        setCredBanner({
          title: "New temporary manager password",
          value: res.temp_password,
        });
      } else {
        setToast(`Manager ${action} completed.`);
      }
      await openHotelDetail(hotelId);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Action failed");
    }
  }

  async function handleOpenSupportView(hotelId: string) {
    setError(null);
    try {
      const res = await apiRequest<{ access_token: string }>(
        `/platform/hotels/${hotelId}/support-session`,
        { method: "POST" },
      );
      await switchSessionToken(res.access_token);
      navigate("/manager");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to open support view");
    }
  }

  async function copyCred(value: string) {
    await navigator.clipboard.writeText(value);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div className="flex min-h-screen bg-ivory text-ink">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-gold-500/20 bg-navy-950 text-ivory md:sticky md:top-0 md:flex md:h-screen">
        <div className="border-b border-gold-500/20 px-4 py-4">
          <div className="flex items-baseline gap-2">
            <span className="font-display text-2xl font-semibold text-ivory">Tamam</span>
            <span className="text-[11px] font-semibold uppercase tracking-widest text-gold-300">
              Platform
            </span>
          </div>
          <p className="mt-1 text-[11px] text-slate-400">Multi-tenant SaaS Console</p>
        </div>

        <nav className="flex-1 space-y-1 p-3">
          {(
            [
              ["overview", "Overview", Activity],
              ["hotels", "Hotels", Building2],
              ["usage", "LLM Usage", Cpu],
              ["audit", "Platform Audit", FileSearch],
            ] as const
          ).map(([key, label, Icon]) => (
            <button
              key={key}
              type="button"
              onClick={() => setTab(key)}
              className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium transition ${
                tab === key
                  ? "bg-navy-800 text-gold-300"
                  : "text-slate-300 hover:bg-white/5 hover:text-ivory"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{label}</span>
            </button>
          ))}
        </nav>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 border-b border-line bg-white/95 px-6 py-3.5 backdrop-blur">
          <div className="flex items-center gap-2">
            <Shield className="h-4 w-4 text-gold-300" />
            <span className="font-display text-lg font-semibold text-navy-950">
              Tamam Platform Administration
            </span>
            <Badge tone="gold">Super Admin</Badge>
          </div>
          <div className="flex items-center gap-3">
            <span className="text-xs text-muted">{user?.email}</span>
            <Button variant="secondary" size="sm" onClick={logout} className="border-line text-ink">
              <LogOut className="h-3.5 w-3.5" />
              <span>Log out</span>
            </Button>
          </div>
        </header>

        <main className="flex-1 space-y-6 p-6">
          {error && <Toast tone="danger" message={error} />}
          {toast && <Toast tone="success" message={toast} />}

          {credBanner && (
            <Card className="border-gold-500/50 bg-sand/70">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="text-xs font-semibold text-gold-300">{credBanner.title}</div>
                  <div className="mt-1 font-mono text-sm font-bold text-ink">
                    {credBanner.value}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void copyCred(credBanner.value)}
                    className="border-line text-ink"
                  >
                    {copied ? <Check className="h-3.5 w-3.5 text-success" /> : <Copy className="h-3.5 w-3.5" />}
                    <span>{copied ? "Copied" : "Copy"}</span>
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setCredBanner(null)}>
                    Dismiss
                  </Button>
                </div>
              </div>
            </Card>
          )}

          {loading ? (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {Array.from({ length: 8 }).map((_, i) => (
                <Skeleton key={i} className="h-24 w-full" />
              ))}
            </div>
          ) : (
            <>
              {tab === "overview" && overview && (
                <div className="space-y-6">
                  <div className="flex items-end justify-between">
                    <div>
                      <h1 className="font-display text-3xl font-semibold text-navy-950">
                        Platform Overview
                      </h1>
                      <p className="mt-1 text-sm text-muted">
                        Live tenant health, 30-day operations volume, and monthly LLM consumption.
                      </p>
                    </div>
                    <Button size="sm" variant="secondary" onClick={() => void loadAll()} className="border-line text-ink">
                      <RefreshCw className="h-3.5 w-3.5" />
                      <span>Refresh</span>
                    </Button>
                  </div>

                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                    {[
                      ["Hotels (active)", overview.counts.hotels_active],
                      ["Suspended", overview.counts.hotels_suspended],
                      ["Managers", overview.counts.managers],
                      ["Staff", overview.counts.staff],
                      ["Rooms", overview.counts.rooms],
                      ["Active stays", overview.counts.stays],
                      ["Tasks (30d)", overview.counts.tasks_30d],
                      ["Agent runs (30d)", overview.counts.agent_runs_30d],
                      ["Approvals", overview.counts.approvals],
                      ["Emergencies", overview.counts.emergencies],
                      ["LLM calls (mo)", overview.counts.llm_calls_month],
                      ["Tokens (mo)", overview.counts.llm_tokens_month.toLocaleString()],
                    ].map(([label, value]) => (
                      <Card key={String(label)} className="p-4">
                        <div className="text-xs text-muted">{label}</div>
                        <div className="mt-1 font-mono text-2xl font-semibold tabular-nums text-navy-950">
                          {value}
                        </div>
                      </Card>
                    ))}
                  </div>

                  <Card>
                    <h2 className="mb-3 text-sm font-semibold text-navy-950">Hotels</h2>
                    <Table>
                      <thead className="sticky top-0 bg-sand text-muted">
                        <tr>
                          <th className="px-3 py-2.5 font-medium">Hotel</th>
                          <th className="px-3 py-2.5 font-medium">Status</th>
                          <th className="px-3 py-2.5 font-medium">Managers</th>
                          <th className="px-3 py-2.5 font-medium">Staff</th>
                          <th className="px-3 py-2.5 font-medium">Rooms</th>
                          <th className="px-3 py-2.5 font-medium">Tasks (30d)</th>
                          <th className="px-3 py-2.5 font-medium">Median ack</th>
                          <th className="px-3 py-2.5 font-medium">Last activity</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line">
                        {overview.hotels.map((h) => (
                          <tr
                            key={h.id}
                            onClick={() => void openHotelDetail(h.id)}
                            className="cursor-pointer hover:bg-ivory/60"
                          >
                            <td className="px-3 py-2.5">
                              <div className="font-semibold text-navy-950">{h.name}</div>
                              <div className="font-mono text-[11px] text-muted">
                                /h/{h.slug} · {h.city}
                              </div>
                            </td>
                            <td className="px-3 py-2.5">
                              <Badge tone={h.status === "active" ? "success" : "danger"}>
                                {h.status}
                              </Badge>
                            </td>
                            <td className="px-3 py-2.5 font-mono tabular-nums">{h.managers}</td>
                            <td className="px-3 py-2.5 font-mono tabular-nums">{h.staff}</td>
                            <td className="px-3 py-2.5 font-mono tabular-nums">{h.rooms}</td>
                            <td className="px-3 py-2.5 font-mono tabular-nums">{h.tasks_30d}</td>
                            <td className="px-3 py-2.5 font-mono tabular-nums">
                              {h.median_ack_min !== null && h.median_ack_min !== undefined
                                ? `${h.median_ack_min}m`
                                : "–"}
                            </td>
                            <td className="px-3 py-2.5 text-xs text-muted">
                              {h.last_activity
                                ? new Date(h.last_activity).toLocaleString()
                                : "–"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </Table>
                  </Card>
                </div>
              )}

              {tab === "hotels" && (
                <div className="space-y-6">
                  <div className="flex items-end justify-between">
                    <div>
                      <h1 className="font-display text-3xl font-semibold text-navy-950">Hotels</h1>
                      <p className="mt-1 text-sm text-muted">
                        Provision isolated hotel tenants, manage managers, and inspect dashboards.
                      </p>
                    </div>
                    <Button size="sm" onClick={() => setCreateOpen(true)}>
                      <Plus className="h-3.5 w-3.5" />
                      <span>New hotel</span>
                    </Button>
                  </div>

                  <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                    {hotels.map((h) => (
                      <Card key={h.id} className="flex flex-col justify-between gap-4">
                        <div className="flex items-start justify-between gap-3">
                          <div>
                            <h3 className="font-display text-xl font-semibold text-navy-950">
                              {h.name}
                            </h3>
                            <p className="font-mono text-xs text-muted">
                              /h/{h.slug} · {h.city} · {h.timezone}
                            </p>
                          </div>
                          <Badge tone={h.status === "active" ? "success" : "danger"}>
                            {h.status}
                          </Badge>
                        </div>

                        <div className="flex flex-wrap gap-2">
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => void openHotelDetail(h.id)}
                            className="border-line text-ink"
                          >
                            <span>Manage &amp; Managers</span>
                          </Button>
                          {h.status === "active" && (
                            <Button
                              size="sm"
                              onClick={() => void handleOpenSupportView(h.id)}
                            >
                              <ExternalLink className="h-3.5 w-3.5" />
                              <span>Support view</span>
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => void handleHotelStatus(h)}
                            className="border-line text-ink"
                          >
                            {h.status === "active" ? "Suspend" : "Reactivate"}
                          </Button>
                        </div>
                      </Card>
                    ))}
                  </div>
                </div>
              )}

              {tab === "usage" && usage && (
                <div className="space-y-6">
                  <div>
                    <h1 className="font-display text-3xl font-semibold text-navy-950">LLM Usage</h1>
                    <p className="mt-1 text-sm text-muted">
                      Total calls and tokens recorded per hotel from provider responses.
                    </p>
                  </div>

                  <div className="grid grid-cols-2 gap-4 sm:w-96">
                    <Card className="p-4">
                      <div className="text-xs text-muted">Total LLM calls</div>
                      <div className="mt-1 font-mono text-2xl font-semibold tabular-nums">
                        {usage.total_calls.toLocaleString()}
                      </div>
                    </Card>
                    <Card className="p-4">
                      <div className="text-xs text-muted">Total tokens</div>
                      <div className="mt-1 font-mono text-2xl font-semibold tabular-nums">
                        {usage.total_tokens.toLocaleString()}
                      </div>
                    </Card>
                  </div>

                  <Card>
                    <Table>
                      <thead className="sticky top-0 bg-sand text-muted">
                        <tr>
                          <th className="px-3 py-2.5 font-medium">Hotel</th>
                          <th className="px-3 py-2.5 font-medium">LLM Calls</th>
                          <th className="px-3 py-2.5 font-medium">Prompt Tokens</th>
                          <th className="px-3 py-2.5 font-medium">Completion Tokens</th>
                          <th className="px-3 py-2.5 font-medium">Total Tokens</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line">
                        {usage.by_hotel.map((row) => (
                          <tr key={row.hotel_id}>
                            <td className="px-3 py-2.5 font-semibold">{row.hotel_name}</td>
                            <td className="px-3 py-2.5 font-mono tabular-nums">{row.llm_calls}</td>
                            <td className="px-3 py-2.5 font-mono tabular-nums">
                              {row.prompt_tokens.toLocaleString()}
                            </td>
                            <td className="px-3 py-2.5 font-mono tabular-nums">
                              {row.completion_tokens.toLocaleString()}
                            </td>
                            <td className="px-3 py-2.5 font-mono tabular-nums font-semibold">
                              {row.total_tokens.toLocaleString()}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </Table>
                  </Card>
                </div>
              )}

              {tab === "audit" && audit && (
                <div className="space-y-6">
                  <div>
                    <h1 className="font-display text-3xl font-semibold text-navy-950">
                      Platform Audit Log
                    </h1>
                    <p className="mt-1 text-sm text-muted">
                      Immutable record of all super admin actions ({audit.total} events).
                    </p>
                  </div>
                  <Card>
                    {audit.items.length === 0 ? (
                      <EmptyState title="No platform audit events yet" />
                    ) : (
                      <Table>
                        <thead className="sticky top-0 bg-sand text-muted">
                          <tr>
                            <th className="px-3 py-2.5 font-medium">Time</th>
                            <th className="px-3 py-2.5 font-medium">Actor</th>
                            <th className="px-3 py-2.5 font-medium">Action</th>
                            <th className="px-3 py-2.5 font-medium">Hotel</th>
                            <th className="px-3 py-2.5 font-medium">Note</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-line">
                          {audit.items.map((ev) => (
                            <tr key={ev.id}>
                              <td className="px-3 py-2 font-mono text-xs text-muted">
                                {ev.timestamp ? new Date(ev.timestamp).toLocaleString() : "–"}
                              </td>
                              <td className="px-3 py-2 text-xs">{ev.actor_email}</td>
                              <td className="px-3 py-2 font-mono text-xs text-gold-300">
                                {ev.action}
                              </td>
                              <td className="px-3 py-2 font-mono text-xs text-muted">
                                {ev.target_hotel_id ?? "–"}
                              </td>
                              <td className="px-3 py-2 text-xs">{ev.note ?? "–"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </Table>
                    )}
                  </Card>
                </div>
              )}
            </>
          )}
        </main>
      </div>

      {/* Create Hotel Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Create hotel"
        subtitle="Provision a new isolated tenant."
      >
        <form onSubmit={(e) => void handleCreateHotel(e)} className="space-y-3.5">
          <Input
            label="Hotel name"
            tone="dark"
            required
            value={hotelName}
            onChange={(e) => setHotelName(e.target.value)}
            placeholder="Palm Royal Resort"
          />
          <p className="text-xs text-muted">
            Public URL slug is generated automatically; city and timezone are detected from the manager&apos;s location.
          </p>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={creatingHotel}>
              {creatingHotel ? "Creating..." : "Create hotel"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Hotel Detail & Managers Modal */}
      <Modal
        open={Boolean(detail)}
        onClose={() => setDetail(null)}
        title={detail?.hotel.name ?? "Hotel"}
        subtitle={detail ? `/h/${detail.hotel.slug} · ${detail.hotel.city}` : undefined}
      >
        {detail && (
          <div className="space-y-5 text-xs">
            <div className="grid grid-cols-3 gap-2">
              <div className="rounded-xl border border-gold-500/20 bg-navy-950/70 p-2.5">
                <div className="text-slate-400">Rooms</div>
                <div className="font-mono text-base font-semibold">{detail.stats.rooms}</div>
              </div>
              <div className="rounded-xl border border-gold-500/20 bg-navy-950/70 p-2.5">
                <div className="text-slate-400">Staff</div>
                <div className="font-mono text-base font-semibold">{detail.stats.staff}</div>
              </div>
              <div className="rounded-xl border border-gold-500/20 bg-navy-950/70 p-2.5">
                <div className="text-slate-400">LLM Tokens</div>
                <div className="font-mono text-base font-semibold">
                  {detail.usage.total_tokens.toLocaleString()}
                </div>
              </div>
            </div>

            {detail.hotel.status === "active" && (
              <Button
                className="w-full"
                onClick={() => void handleOpenSupportView(detail.hotel.id)}
              >
                <ExternalLink className="h-4 w-4" />
                <span>Open hotel dashboard (support view)</span>
              </Button>
            )}

            {credBanner && (
              <div className="rounded-xl border border-gold-500/50 bg-navy-950 p-3">
                <div className="text-xs font-semibold text-gold-300">{credBanner.title}</div>
                <div className="mt-1 break-all font-mono text-sm font-bold text-ivory">
                  {credBanner.value}
                </div>
                <p className="mt-1 text-[11px] text-slate-400">
                  Copy and share this with the manager now — it is not stored in plain text. They sign in at /login (Team sign in).
                </p>
                <div className="mt-2 flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void copyCred(credBanner.value)}
                  >
                    {copied ? <Check className="h-3.5 w-3.5 text-success" /> : <Copy className="h-3.5 w-3.5" />}
                    <span>{copied ? "Copied" : "Copy"}</span>
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setCredBanner(null)}>
                    Dismiss
                  </Button>
                </div>
              </div>
            )}

            <div className="space-y-2 border-t border-gold-500/20 pt-3">
              <div className="font-semibold uppercase tracking-wider text-gold-300">Managers</div>
              {detail.managers.length === 0 ? (
                <p className="text-slate-400">No managers assigned yet.</p>
              ) : (
                <ul className="space-y-2">
                  {detail.managers.map((m) => (
                    <li
                      key={m.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-gold-500/20 bg-navy-950/70 p-2.5"
                    >
                      <div>
                        <div className="font-semibold text-ivory">{m.name}</div>
                        <div className="text-[11px] text-slate-400">{m.email}</div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() =>
                            void handleManagerAction(detail.hotel.id, m.id, "reset-password")
                          }
                        >
                          <KeyRound className="h-3 w-3" />
                        </Button>
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() =>
                            void handleManagerAction(
                              detail.hotel.id,
                              m.id,
                              m.active ? "deactivate" : "reactivate",
                            )
                          }
                        >
                          {m.active ? (
                            <UserX className="h-3 w-3 text-rose-300" />
                          ) : (
                            <UserCheck className="h-3 w-3 text-emerald-300" />
                          )}
                        </Button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <form
              onSubmit={(e) => void handleAddManager(e)}
              className="space-y-2.5 border-t border-gold-500/20 pt-3"
            >
              <div className="font-semibold uppercase tracking-wider text-gold-300">
                Add manager
              </div>
              <Input
                label="Name"
                tone="dark"
                required
                value={mgrName}
                onChange={(e) => setMgrName(e.target.value)}
              />
              <Input
                label="Email"
                tone="dark"
                type="email"
                required
                value={mgrEmail}
                onChange={(e) => setMgrEmail(e.target.value)}
              />
              <Select
                label="Onboarding"
                tone="dark"
                value={mgrAccessMode}
                onChange={(e) =>
                  setMgrAccessMode(e.target.value as "temp_password" | "invite_link")
                }
              >
                <option value="temp_password">Temporary password (forced change)</option>
                <option value="invite_link">One-time invite link</option>
              </Select>
              <Button type="submit" disabled={addingMgr} className="w-full">
                {addingMgr ? "Adding..." : "Add manager"}
              </Button>
            </form>
          </div>
        )}
      </Modal>
    </div>
  );
}
