import { useCallback, useEffect, useState } from "react";
import { AgentRunsTab } from "../components/manager/AgentRunsTab";
import { ApprovalsTab } from "../components/manager/ApprovalsTab";
import { AuditLogTab } from "../components/manager/AuditLogTab";
import { DemoControlsTab } from "../components/manager/DemoControlsTab";
import { OverviewTab } from "../components/manager/OverviewTab";
import { SandboxDataTab } from "../components/manager/SandboxDataTab";
import { SecurityTab } from "../components/manager/SecurityTab";
import { TaskBoardTab } from "../components/manager/TaskBoardTab";
import { TranslationsTab } from "../components/manager/TranslationsTab";
import { useAuth } from "../context/AuthContext";
import { apiRequest } from "../lib/api";

type ManagerTab =
  | "overview"
  | "board"
  | "approvals"
  | "audit"
  | "agent-runs"
  | "translations"
  | "security"
  | "demo"
  | "sandbox";

interface AlertItem {
  id: string;
  type: string;
  room: string;
  guest_name: string;
  summary: string;
  created_at: string;
}

/**
 * Manager dashboard with live emergency alert banner and operational tabs.
 */
export function ManagerPage() {
  const { user, logout } = useAuth();
  const [activeTab, setActiveTab] = useState<ManagerTab>("overview");
  const [pendingApprovals, setPendingApprovals] = useState(0);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);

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
    }, 5000);
    return () => window.clearInterval(timer);
  }, [pollStatus]);

  async function handleAcknowledgeAlert(alertId: string) {
    await apiRequest(`/manager/alerts/${alertId}/acknowledge`, { method: "POST" });
    await pollStatus();
  }

  return (
    <main className="min-h-screen p-6">
      <div className="mx-auto max-w-7xl space-y-6">
        {alerts.length > 0 && (
          <div className="space-y-2">
            {alerts.map((alert) => (
              <div
                key={alert.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/60 bg-rose-950/80 px-4 py-3 text-sm text-rose-100"
              >
                <div>
                  <span className="mr-2 rounded bg-rose-600 px-2 py-0.5 text-xs font-bold uppercase text-white">
                    EMERGENCY: {alert.type}
                  </span>
                  <span className="font-semibold">Room {alert.room}</span> ({alert.guest_name}) —{" "}
                  <span>{alert.summary}</span>
                </div>
                <button
                  type="button"
                  onClick={() => void handleAcknowledgeAlert(alert.id)}
                  className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-500"
                >
                  Acknowledge
                </button>
              </div>
            ))}
          </div>
        )}

        <header className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-800 bg-slate-900 p-5">
          <div>
            <div className="flex items-center gap-3">
              <h1 className="text-xl font-semibold tracking-tight text-white">Tamam</h1>
              <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium uppercase text-emerald-400">
                {user?.role}
              </span>
            </div>
            <p className="mt-1 text-sm text-slate-400">
              {user?.name} · Al Noor Grand Dubai
            </p>
          </div>

          <div className="flex items-center gap-3">
            <nav className="flex flex-wrap gap-1 rounded-lg border border-slate-800 bg-slate-950 p-1">
              {(
                [
                  ["overview", "Overview"],
                  ["board", "Task Board"],
                  ["approvals", "Approvals"],
                  ["audit", "Audit Log"],
                  ["agent-runs", "Agent runs"],
                  ["translations", "Translations"],
                  ["security", "Security"],
                  ["demo", "Demo controls"],
                  ["sandbox", "Sandbox Data"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setActiveTab(key)}
                  className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition ${
                    activeTab === key
                      ? "bg-slate-800 text-white"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <span>{label}</span>
                  {key === "approvals" && pendingApprovals > 0 && (
                    <span className="rounded-full bg-amber-500 px-1.5 py-0.5 text-[10px] font-semibold leading-none text-slate-950">
                      {pendingApprovals}
                    </span>
                  )}
                </button>
              ))}
            </nav>

            <button
              type="button"
              onClick={logout}
              className="rounded-lg bg-slate-800 px-4 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-700"
            >
              Log out
            </button>
          </div>
        </header>

        {activeTab === "overview" && <OverviewTab />}
        {activeTab === "board" && <TaskBoardTab />}
        {activeTab === "approvals" && (
          <ApprovalsTab onPendingCountChange={setPendingApprovals} />
        )}
        {activeTab === "audit" && <AuditLogTab />}
        {activeTab === "agent-runs" && <AgentRunsTab />}
        {activeTab === "translations" && <TranslationsTab />}
        {activeTab === "security" && <SecurityTab />}
        {activeTab === "demo" && <DemoControlsTab />}
        {activeTab === "sandbox" && <SandboxDataTab />}
      </div>
    </main>
  );
}
