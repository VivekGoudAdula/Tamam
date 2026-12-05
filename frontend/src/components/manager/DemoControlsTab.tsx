import { useCallback, useEffect, useState } from "react";
import { Button, Card, Select, Skeleton, Table, Toast } from "../ui";
import { apiRequest } from "../../lib/api";

type SimBehavior = "off" | "normal" | "silent" | "stuck" | "false_completion";

interface SimStaffItem {
  id: string;
  name: string;
  department: string;
  role: string;
  sim_behavior: SimBehavior;
}

const BEHAVIORS: SimBehavior[] = ["off", "normal", "silent", "stuck", "false_completion"];

/**
 * Manager Demo Controls tab for SLA speed (Normal / Fast x10) and simulated staff behaviors.
 */
export function DemoControlsTab() {
  const [slaScale, setSlaScale] = useState<number>(1.0);
  const [staff, setStaff] = useState<SimStaffItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [savingScale, setSavingScale] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const loadControls = useCallback(async () => {
    try {
      const [settingsRes, simRes] = await Promise.all([
        apiRequest<{ sla_scale: number }>("/manager/settings"),
        apiRequest<SimStaffItem[]>("/manager/simulation"),
      ]);
      setSlaScale(settingsRes.sla_scale);
      setStaff(simRes);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadControls();
  }, [loadControls]);

  async function handleScaleChange(nextScale: number) {
    setSavingScale(true);
    try {
      const res = await apiRequest<{ sla_scale: number }>("/manager/settings", {
        method: "PATCH",
        body: JSON.stringify({ sla_scale: nextScale }),
      });
      setSlaScale(res.sla_scale);
      setToast(`SLA speed set to ${nextScale === 0.1 ? "Fast (x10)" : "Normal (1x)"}.`);
    } finally {
      setSavingScale(false);
    }
  }

  async function handleBehaviorChange(staffId: string, behavior: SimBehavior) {
    setStaff((prev) =>
      prev.map((m) => (m.id === staffId ? { ...m, sim_behavior: behavior } : m)),
    );
    await apiRequest("/manager/simulation", {
      method: "PATCH",
      body: JSON.stringify({ staff_id: staffId, behavior }),
    });
    setToast("Simulated staff behavior updated.");
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="font-display text-3xl font-semibold text-navy-950">Demo Controls</h2>
        <p className="mt-1 text-sm text-muted">
          Adjust SLA speed and configure simulated staff behaviors for live demonstrations.
        </p>
      </div>

      {toast && <Toast tone="success" message={toast} />}

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h3 className="text-base font-semibold text-navy-950">SLA speed</h3>
            <p className="mt-0.5 text-xs text-muted">
              Scale all acknowledgement, completion, and simulated staff timers.
            </p>
          </div>
          <div className="flex gap-2">
            <Button
              size="sm"
              variant={slaScale === 1.0 ? "primary" : "secondary"}
              disabled={savingScale}
              onClick={() => void handleScaleChange(1.0)}
              className={slaScale === 1.0 ? "" : "border-line text-ink"}
            >
              Normal (1x)
            </Button>
            <Button
              size="sm"
              variant={slaScale === 0.1 ? "primary" : "secondary"}
              disabled={savingScale}
              onClick={() => void handleScaleChange(0.1)}
              className={slaScale === 0.1 ? "" : "border-line text-ink"}
            >
              Fast (x10)
            </Button>
          </div>
        </div>
      </Card>

      <Card>
        <h3 className="text-base font-semibold text-navy-950">Simulated staff</h3>
        <p className="mt-0.5 text-xs text-muted">
          Configure automated staff responses for tracking and recovery demos.
        </p>

        <div className="mt-4">
          {loading ? (
            <div className="space-y-2">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          ) : (
            <Table>
              <thead className="sticky top-0 bg-sand text-muted">
                <tr>
                  <th className="px-3 py-2.5 font-medium">Name</th>
                  <th className="px-3 py-2.5 font-medium">Department</th>
                  <th className="px-3 py-2.5 font-medium">Role</th>
                  <th className="px-3 py-2.5 font-medium">Behavior</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {staff.map((member) => (
                  <tr key={member.id} className="transition hover:bg-ivory">
                    <td className="px-3 py-2 font-medium text-navy-950">{member.name}</td>
                    <td className="px-3 py-2 font-mono text-muted">{member.department}</td>
                    <td className="px-3 py-2 text-muted">{member.role}</td>
                    <td className="px-3 py-2">
                      <Select
                        value={member.sim_behavior}
                        onChange={(e) =>
                          void handleBehaviorChange(member.id, e.target.value as SimBehavior)
                        }
                        className="w-44 py-1 text-xs"
                      >
                        {BEHAVIORS.map((b) => (
                          <option key={b} value={b}>
                            {b}
                          </option>
                        ))}
                      </Select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </div>
      </Card>
    </div>
  );
}
