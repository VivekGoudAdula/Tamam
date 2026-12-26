import { useAuth } from "../../context/AuthContext";
import { AlertOctagon, CheckCircle2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, EmptyState, Skeleton, Toast } from "../ui";
import { apiRequest } from "../../lib/api";

interface AlertItem {
  id: string;
  type: string;
  room: string;
  guest_name: string;
  summary: string;
  task_id?: string;
  created_at: string;
}

interface AlertsTabProps {
  onAlertsChanged?: () => void;
}

/**
 * Manager Emergency Alerts view showing unacknowledged alerts with quick acknowledge.
 */
export function AlertsTab({ onAlertsChanged }: AlertsTabProps) {
  const zone = useAuth().user?.hotel_timezone || "UTC";
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const loadAlerts = useCallback(async () => {
    try {
      const data = await apiRequest<AlertItem[]>("/manager/alerts");
      setAlerts(data);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAlerts();
    const timer = window.setInterval(() => {
      void loadAlerts();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [loadAlerts]);

  async function handleAcknowledge(id: string) {
    setBusyId(id);
    try {
      await apiRequest(`/manager/alerts/${id}/acknowledge`, { method: "POST" });
      setToast("Alert acknowledged.");
      await loadAlerts();
      onAlertsChanged?.();
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="font-display text-3xl font-semibold text-navy-950">Emergency Alerts</h2>
        <p className="mt-1 text-sm text-muted">
          Active medical, fire, security, and SLA escalation alerts requiring duty manager action.
        </p>
      </div>

      {toast && <Toast tone="success" message={toast} />}

      {loading ? (
        <div className="space-y-3">
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-20 w-full" />
        </div>
      ) : alerts.length === 0 ? (
        <EmptyState
          title="No active emergency alerts"
          description="All emergency and escalation alerts have been acknowledged."
        />
      ) : (
        <div className="space-y-3">
          {alerts.map((alert) => (
            <Card key={alert.id} className="border-danger/40 bg-white">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="flex items-start gap-3">
                  <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-danger/10 text-danger">
                    <AlertOctagon className="h-5 w-5" />
                  </div>
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone="danger">{alert.type.toUpperCase()}</Badge>
                      <span className="font-semibold text-navy-950">Room {alert.room}</span>
                      <span className="text-xs text-muted">· {alert.guest_name}</span>
                    </div>
                    <p className="mt-1 text-sm text-ink">{alert.summary}</p>
                    <p className="mt-1 font-mono text-[11px] tabular-nums text-muted">
                      {new Date(alert.created_at).toLocaleString("en-GB", {
                        timeZone: zone,
                      })}
                    </p>
                  </div>
                </div>

                <Button
                  size="sm"
                  disabled={busyId === alert.id}
                  onClick={() => void handleAcknowledge(alert.id)}
                  className="bg-danger text-white border-danger hover:bg-danger/90"
                >
                  <CheckCircle2 className="h-4 w-4" />
                  <span>{busyId === alert.id ? "Acknowledging..." : "Acknowledge"}</span>
                </Button>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
