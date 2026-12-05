import { useCallback, useEffect, useState } from "react";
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
  const [savingScale, setSavingScale] = useState(false);

  const loadControls = useCallback(async () => {
    const [settingsRes, simRes] = await Promise.all([
      apiRequest<{ sla_scale: number }>("/manager/settings"),
      apiRequest<SimStaffItem[]>("/manager/simulation"),
    ]);
    setSlaScale(settingsRes.sla_scale);
    setStaff(simRes);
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
  }

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-white">SLA speed</h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Scale all acknowledgement, completion, and simulated staff timers.
            </p>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={savingScale}
              onClick={() => void handleScaleChange(1.0)}
              className={`rounded-lg px-4 py-2 text-xs font-medium transition ${
                slaScale === 1.0
                  ? "bg-emerald-600 text-white"
                  : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              Normal (1x)
            </button>
            <button
              type="button"
              disabled={savingScale}
              onClick={() => void handleScaleChange(0.1)}
              className={`rounded-lg px-4 py-2 text-xs font-medium transition ${
                slaScale === 0.1
                  ? "bg-amber-600 text-white"
                  : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              Fast (x10)
            </button>
          </div>
        </div>
      </section>

      <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <h2 className="text-base font-semibold text-white">Simulated staff</h2>
        <p className="mt-0.5 text-xs text-slate-400">
          Configure automated staff responses for live tracking and recovery demos.
        </p>

        <div className="mt-4 overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-slate-400">
                <th className="px-3 py-2 font-medium">Name</th>
                <th className="px-3 py-2 font-medium">Department</th>
                <th className="px-3 py-2 font-medium">Role</th>
                <th className="px-3 py-2 font-medium">Behavior</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {staff.map((member) => (
                <tr key={member.id} className="hover:bg-slate-950/40">
                  <td className="px-3 py-2 font-medium text-slate-100">{member.name}</td>
                  <td className="px-3 py-2 font-mono text-slate-300">{member.department}</td>
                  <td className="px-3 py-2 text-slate-400">{member.role}</td>
                  <td className="px-3 py-2">
                    <select
                      value={member.sim_behavior}
                      onChange={(e) =>
                        void handleBehaviorChange(member.id, e.target.value as SimBehavior)
                      }
                      className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-white focus:border-emerald-500 focus:outline-none"
                    >
                      {BEHAVIORS.map((b) => (
                        <option key={b} value={b}>
                          {b}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
