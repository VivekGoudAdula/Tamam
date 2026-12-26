import {
  Activity,
  AlertOctagon,
  Award,
  Building2,
  Calculator,
  CalendarCheck,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  CreditCard,
  FileSearch,
  Globe,
  Inbox,
  KeyRound,
  LogOut,
  Menu,
  MessageSquare,
  Sliders,
  Star,
  UserCheck,
  Users,
  UtensilsCrossed,
  X,
  type LucideIcon,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { AlertsTab } from "../components/manager/AlertsTab";
import { ApprovalsTab } from "../components/manager/ApprovalsTab";
import { AuditLogTab } from "../components/manager/AuditLogTab";
import { BookingSettingsTab } from "../components/manager/BookingSettingsTab";
import { BookingsTab } from "../components/manager/BookingsTab";
import { ConciergeTab } from "../components/manager/ConciergeTab";
import { DiningTab } from "../components/manager/DiningTab";
import { FeedbackTab } from "../components/manager/FeedbackTab";
import { VoiceTab } from "../components/manager/VoiceTab";
import { HotelSetupTab } from "../components/manager/HotelSetupTab";
import { LeadsInboxTab } from "../components/manager/LeadsInboxTab";
import { OverviewTab } from "../components/manager/OverviewTab";
import { PaymentSettingsTab } from "../components/manager/PaymentSettingsTab";
import { PaymentsTab } from "../components/manager/PaymentsTab";
import { PublicPageTab } from "../components/manager/PublicPageTab";
import { RoiCalculatorTab } from "../components/manager/RoiCalculatorTab";
import { ScorecardTab } from "../components/manager/ScorecardTab";
import { StayAccessTab } from "../components/manager/StayAccessTab";
import { TaskBoardTab } from "../components/manager/TaskBoardTab";
import { TeamTab } from "../components/manager/TeamTab";
import { Button } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { apiRequest } from "../lib/api";

type ManagerTab =
  | "overview"
  | "board"
  | "stay-access"
  | "team"
  | "hotel-setup"
  | "public-page"
  | "bookings"
  | "dining"
  | "booking-settings"
  | "payments"
  | "payment-settings"
  | "leads"
  | "concierge"
  | "feedback"
  | "voice"
  | "approvals"
  | "alerts"
  | "scorecard"
  | "roi"
  | "audit";

interface AlertItem {
  id: string;
  type: string;
  room: string;
  guest_name: string;
  summary: string;
  created_at: string;
}

function formatHotelClock(timeZone: string): string {
  return new Date().toLocaleTimeString("en-GB", {
    timeZone,
    hour: "2-digit",
    minute: "2-digit",
  });
}

/**
 * Manager application shell with collapsible sidebar, mobile bottom sheet, and hotel clock.
 */
export function ManagerPage() {
  const { user, logout, switchSessionToken } = useAuth();
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState<ManagerTab>("overview");
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [pendingApprovals, setPendingApprovals] = useState(0);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const zone = user?.hotel_timezone || "UTC";
  const [hotelTime, setHotelTime] = useState(() => formatHotelClock(zone));

  const pollStatus = useCallback(async () => {
    try {
      const [approvalsRes, alertsRes] = await Promise.all([
        apiRequest<{ pending_count: number }>("/manager/approvals?status=pending"),
        apiRequest<AlertItem[]>("/manager/alerts"),
      ]);
      setPendingApprovals(approvalsRes.pending_count);
      setAlerts(alertsRes);
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, []);

  useEffect(() => {
    void pollStatus();
    const timer = window.setInterval(() => {
      void pollStatus();
      setHotelTime(formatHotelClock(zone));
    }, 5000);
    return () => window.clearInterval(timer);
  }, [pollStatus, zone]);

  useEffect(() => {
    if (!user || user.support_view || !user.hotel_id || user.hotel_timezone) return;
    const syncKey = `tamam_loc_synced_${user.hotel_id}`;
    if (window.sessionStorage.getItem(syncKey)) return;
    window.sessionStorage.setItem(syncKey, "1");

    const detectedTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone || undefined;
    const syncLocation = async (payload: {
      timezone?: string;
      city?: string;
      country?: string;
    }) => {
      try {
        await apiRequest("/manager/hotel-location", {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
      } catch {
        // Non-blocking background location sync.
      }
    };

    if (detectedTimezone) {
      void syncLocation({ timezone: detectedTimezone });
    }

    if ("geolocation" in navigator) {
      navigator.geolocation.getCurrentPosition(
        async (pos) => {
          try {
            const { latitude, longitude } = pos.coords;
            const res = await fetch(
              `https://nominatim.openstreetmap.org/reverse?format=json&lat=${latitude}&lon=${longitude}`,
            );
            if (!res.ok) return;
            const data = (await res.json()) as {
              address?: {
                city?: string;
                town?: string;
                village?: string;
                state?: string;
                country?: string;
              };
            };
            const city =
              data.address?.city || data.address?.town || data.address?.village || data.address?.state;
            const country = data.address?.country;
            if (city || country) {
              await syncLocation({
                timezone: detectedTimezone,
                city,
                country,
              });
            }
          } catch {
            // Ignore reverse-geocode errors when offline.
          }
        },
        () => {
          // Permission denied or unavailable; browser timezone already synced.
        },
        { timeout: 8000, maximumAge: 3600000 },
      );
    }
  }, [user]);

  async function handleAcknowledgeAlert(alertId: string) {
    await apiRequest(`/manager/alerts/${alertId}/acknowledge`, { method: "POST" });
    await pollStatus();
  }

  async function handleExitSupportView() {
    const returnToken = window.sessionStorage.getItem("tamam_platform_return_token");
    if (returnToken) {
      window.sessionStorage.removeItem("tamam_platform_return_token");
      await switchSessionToken(returnToken);
      navigate("/platform");
    } else {
      logout();
    }
  }

  const mods = user?.modules;
  const navGroups: {
    label: string;
    items: {
      key: ManagerTab;
      label: string;
      icon: LucideIcon;
      badge?: number;
      danger?: boolean;
    }[];
  }[] = [
    {
      label: "Operations",
      items: [
        { key: "overview" as const, label: "Overview", icon: Activity },
        { key: "board" as const, label: "Task board", icon: ClipboardList },
        { key: "stay-access" as const, label: "Stay access", icon: KeyRound },
        { key: "team" as const, label: "Team", icon: Users },
        { key: "hotel-setup" as const, label: "Hotel setup", icon: Building2 },
        { key: "approvals" as const, label: "Approvals", icon: UserCheck, badge: pendingApprovals },
        { key: "alerts" as const, label: "Emergency alerts", icon: AlertOctagon, badge: alerts.length, danger: true },
      ],
    },
    {
      label: "Public & Concierge",
      items: [
        { key: "public-page" as const, label: "Public page", icon: Globe },
        ...(!mods || mods.booking
          ? [
              { key: "bookings" as const, label: "Bookings", icon: CalendarCheck },
              { key: "booking-settings" as const, label: "Booking settings", icon: Sliders },
              { key: "payments" as const, label: "Payments", icon: CreditCard },
              { key: "payment-settings" as const, label: "Payment settings", icon: Sliders },
            ]
          : []),
        ...(!mods || mods.tables ? [{ key: "dining" as const, label: "Restaurants", icon: UtensilsCrossed }] : []),
        ...(!mods || mods.leads_concierge
          ? [
              { key: "leads" as const, label: "Leads inbox", icon: Inbox },
              { key: "concierge" as const, label: "Concierge", icon: MessageSquare },
            ]
          : []),
        ...(!mods || mods.feedback ? [{ key: "feedback" as const, label: "Feedback", icon: Star }] : []),
        ...(mods?.voice ? [{ key: "voice" as const, label: "Voice & Calls", icon: MessageSquare }] : []),
      ],
    },
    {
      label: "Proof",
      items: [
        { key: "scorecard" as const, label: "Scorecard", icon: Award },
        { key: "roi" as const, label: "ROI", icon: Calculator },
        { key: "audit" as const, label: "Audit trail", icon: FileSearch },
      ],
    },
  ];

  function selectTab(tab: ManagerTab) {
    setActiveTab(tab);
    setMobileOpen(false);
  }

  return (
    <div className="flex min-h-screen bg-ivory text-ink print:bg-white">
      <aside
        className={`hidden shrink-0 flex-col border-r border-gold-500/20 bg-navy-950 text-ivory transition-all duration-200 md:sticky md:top-0 md:flex md:h-screen print:hidden ${
          collapsed ? "w-16" : "w-60"
        }`}
      >
        <div className="flex h-16 shrink-0 items-center justify-between border-b border-gold-500/20 px-4">
          {!collapsed && (
            <Link to="/" className="flex items-baseline gap-2">
              <span className="font-display text-2xl font-semibold text-ivory">Tamam</span>
              <span lang="ar" dir="rtl" className="font-arabic text-sm text-gold-300">
                تمام
              </span>
            </Link>
          )}
          <button
            type="button"
            aria-label="Toggle sidebar"
            onClick={() => setCollapsed((prev) => !prev)}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-white/10 hover:text-ivory"
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </button>
        </div>

        <nav className="flex-1 space-y-5 overflow-y-auto px-2.5 py-4">
          {navGroups.map((group) => (
            <div key={group.label}>
              {!collapsed && (
                <div className="mb-1.5 px-2.5 text-[10px] font-semibold uppercase tracking-[0.18em] text-gold-300/70">
                  {group.label}
                </div>
              )}
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  const active = activeTab === item.key;
                  return (
                    <button
                      key={item.key}
                      type="button"
                      title={item.label}
                      onClick={() => selectTab(item.key)}
                      className={`flex w-full items-center justify-between rounded-xl px-2.5 py-2 text-xs font-medium transition ${
                        active
                          ? "bg-navy-800 text-gold-300 shadow-sm"
                          : "text-slate-300 hover:bg-white/5 hover:text-ivory"
                      }`}
                    >
                      <span className="flex items-center gap-2.5 truncate">
                        <Icon className="h-4 w-4 shrink-0" />
                        {!collapsed && <span className="truncate">{item.label}</span>}
                      </span>
                      {!collapsed && item.badge !== undefined && item.badge > 0 && (
                        <span
                          className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold tabular-nums ${
                            item.danger
                              ? "bg-danger text-white"
                              : "bg-gold-500 text-navy-950"
                          }`}
                        >
                          {item.badge}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center justify-between gap-3 border-b border-line bg-white/95 px-6 backdrop-blur print:hidden">
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label="Open navigation"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg border border-line p-2 text-ink md:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-display text-lg font-semibold text-navy-950">
                  {user?.hotel_name ?? "Hotel Operations"}
                </span>
                {mods && (
                  <span className="hidden items-center gap-1 text-[10px] font-medium text-muted lg:inline-flex">
                    · Modules: Core
                    {mods.booking && ", Booking"}
                    {mods.tables && ", Tables"}
                    {mods.feedback && ", Feedback"}
                    {mods.leads_concierge && ", Concierge"}
                    {mods.voice && ", Voice"}
                  </span>
                )}
              </div>
              <p className="text-[11px] text-muted">
                {zone} <span className="font-mono tabular-nums">{hotelTime}</span>
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <div className="text-right text-xs">
              <div className="font-semibold text-navy-950">{user?.name}</div>
              <div className="text-[11px] uppercase tracking-wider text-muted">{user?.role}</div>
            </div>
            <Button variant="secondary" size="sm" onClick={logout} className="border-line text-ink">
              <LogOut className="h-3.5 w-3.5" />
              <span>Log out</span>
            </Button>
          </div>
        </header>

        <main className="flex-1 p-6 print:p-0">
          <div className="mx-auto max-w-7xl space-y-6">
            {user?.support_view && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-gold-500/50 bg-navy-900 px-5 py-3 text-xs text-ivory shadow-royal print:hidden">
                <div>
                  <span className="font-semibold text-gold-300">Support View (Read-Only)</span>
                  {" — "}
                  Inspecting {user.hotel_name ?? "hotel"} as Platform Super Admin. Actions are logged and writes are disabled.
                </div>
                <Button size="sm" onClick={() => void handleExitSupportView()}>
                  Exit support view
                </Button>
              </div>
            )}
            {alerts.length > 0 && (
              <div className="space-y-2 print:hidden">
                {alerts.map((alert) => (
                  <div
                    key={alert.id}
                    className="animate-soft-pulse flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-danger/50 bg-danger px-5 py-3.5 text-sm text-white shadow-royal"
                  >
                    <div className="flex items-center gap-3">
                      <AlertOctagon className="h-5 w-5 shrink-0" />
                      <div>
                        <span className="mr-2 rounded bg-white/20 px-2 py-0.5 text-[11px] font-bold uppercase">
                          EMERGENCY: {alert.type}
                        </span>
                        <span className="font-semibold">Room {alert.room}</span> ({alert.guest_name})
                        {" — "}
                        <span>{alert.summary}</span>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleAcknowledgeAlert(alert.id)}
                      className="shrink-0 rounded-full bg-white px-4 py-1.5 text-xs font-semibold text-red-700 shadow-sm transition hover:bg-red-50"
                    >
                      Acknowledge
                    </button>
                  </div>
                ))}
              </div>
            )}

            <div key={activeTab} className="animate-slide-in">
              {activeTab === "overview" && <OverviewTab zone={zone} />}
              {activeTab === "board" && <TaskBoardTab />}
              {activeTab === "stay-access" && <StayAccessTab />}
              {activeTab === "team" && <TeamTab />}
              {activeTab === "hotel-setup" && (
                <HotelSetupTab onOpenTeamTab={() => selectTab("team")} />
              )}
              {activeTab === "approvals" && (
                <ApprovalsTab onPendingCountChange={setPendingApprovals} />
              )}
              {activeTab === "alerts" && <AlertsTab onAlertsChanged={() => void pollStatus()} />}
              {activeTab === "public-page" && <PublicPageTab />}
              {activeTab === "bookings" && <BookingsTab />}
              {activeTab === "dining" && <DiningTab />}
              {activeTab === "booking-settings" && <BookingSettingsTab />}
              {activeTab === "payments" && <PaymentsTab />}
              {activeTab === "payment-settings" && <PaymentSettingsTab />}
              {activeTab === "leads" && <LeadsInboxTab />}
              {activeTab === "concierge" && <ConciergeTab />}
              {activeTab === "feedback" && <FeedbackTab />}
              {activeTab === "voice" && <VoiceTab />}
              {activeTab === "scorecard" && <ScorecardTab />}
              {activeTab === "roi" && <RoiCalculatorTab />}
              {activeTab === "audit" && <AuditLogTab />}
            </div>
          </div>
        </main>
      </div>

      {mobileOpen && (
        <div
          className="fixed inset-0 z-50 flex flex-col justify-end bg-navy-950/70 md:hidden print:hidden"
          onClick={() => setMobileOpen(false)}
        >
          <div
            className="max-h-[80vh] overflow-y-auto rounded-t-2xl border-t border-gold-500/30 bg-navy-950 p-5 text-ivory"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-center justify-between">
              <span className="font-display text-xl font-semibold">Navigation</span>
              <button
                type="button"
                aria-label="Close navigation"
                onClick={() => setMobileOpen(false)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-white/10"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="space-y-4">
              {navGroups.map((group) => (
                <div key={group.label}>
                  <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-widest text-gold-300/70">
                    {group.label}
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    {group.items.map((item) => {
                      const Icon = item.icon;
                      return (
                        <button
                          key={item.key}
                          type="button"
                          onClick={() => selectTab(item.key)}
                          className={`flex items-center justify-between rounded-xl px-3 py-2.5 text-xs font-medium ${
                            activeTab === item.key
                              ? "bg-navy-800 text-gold-300"
                              : "bg-navy-900 text-slate-300"
                          }`}
                        >
                          <span className="flex items-center gap-2 truncate">
                            <Icon className="h-3.5 w-3.5 shrink-0" />
                            <span className="truncate">{item.label}</span>
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
