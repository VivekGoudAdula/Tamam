import { useAuth } from "../../context/AuthContext";
import { Printer } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge, Button, Card, Input } from "../ui";
import { apiRequest } from "../../lib/api";

interface SandboxTimingSummary {
  medianAckMin: number | null;
  medianCompleteMin: number | null;
}

/**
 * Frontend-only ROI calculator with presets, visible formulas, sandbox benchmark, and print view.
 */
export function RoiCalculatorTab() {
  const currency = useAuth().user?.hotel_currency || "";
  const [rooms, setRooms] = useState(200);
  const [requestsPerDay, setRequestsPerDay] = useState(100);
  const [minutesPerRequest, setMinutesPerRequest] = useState(6);
  const [shareSavedPct, setShareSavedPct] = useState(60);
  const [costPerHour, setCostPerHour] = useState(30);
  const [pricePerRoom, setPricePerRoom] = useState(15);
  const [minFee, setMinFee] = useState(2000);
  const [daysPerMonth, setDaysPerMonth] = useState(30);

  const [sandboxTiming, setSandboxTiming] = useState<SandboxTimingSummary>({
    medianAckMin: null,
    medianCompleteMin: null,
  });

  useEffect(() => {
    async function loadBenchmark() {
      try {
        const res = await apiRequest<{
          response_times: {
            assigned_to_acknowledged: { value: number | null };
            created_to_completed: { value: number | null };
          };
        }>("/manager/analytics?range=all");
        setSandboxTiming({
          medianAckMin: res.response_times.assigned_to_acknowledged.value,
          medianCompleteMin: res.response_times.created_to_completed.value,
        });
      } catch {
        // Ignore if unavailable.
      }
    }
    void loadBenchmark();
  }, []);

  function applyPreset(req: number, mins: number, share: number) {
    setRequestsPerDay(req);
    setMinutesPerRequest(mins);
    setShareSavedPct(share);
  }

  const share = shareSavedPct / 100;
  const hoursSaved = ((requestsPerDay * minutesPerRequest * share) / 60) * daysPerMonth;
  const labourValue = hoursSaved * costPerHour;
  const monthlyPrice = Math.max(rooms * pricePerRoom, minFee);
  const multiple = monthlyPrice > 0 ? labourValue / monthlyPrice : 0;

  let verdict: "Strong" | "Marginal" | "Weak" = "Weak";
  let verdictTone: "success" | "warning" | "danger" = "danger";
  if (multiple >= 1.5) {
    verdict = "Strong";
    verdictTone = "success";
  } else if (multiple >= 1.0) {
    verdict = "Marginal";
    verdictTone = "warning";
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-3xl font-semibold text-navy-950">ROI Calculator</h2>
          <p className="mt-1 text-sm text-muted">
            All values in {currency} · Estimates computed locally from typed inputs.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 print:hidden">
          <Button
            size="sm"
            variant="secondary"
            onClick={() => applyPreset(50, 4, 50)}
            className="border-line text-ink"
          >
            Low (50 / 4m / 50%)
          </Button>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => applyPreset(100, 6, 60)}
            className="border-line text-ink"
          >
            Base (100 / 6m / 60%)
          </Button>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => applyPreset(200, 8, 70)}
            className="border-line text-ink"
          >
            High (200 / 8m / 70%)
          </Button>
          <Button size="sm" onClick={() => window.print()}>
            <Printer className="h-3.5 w-3.5" />
            <span>Print</span>
          </Button>
        </div>
      </div>

      <Card className="print:shadow-none">
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          {(
            [
              ["Rooms", rooms, setRooms],
              ["Requests / day", requestsPerDay, setRequestsPerDay],
              ["Coord. min / request", minutesPerRequest, setMinutesPerRequest],
              ["Time saved (%)", shareSavedPct, setShareSavedPct],
              [`Staff cost / hr (${currency})`, costPerHour, setCostPerHour],
              [`Price / room / mo (${currency})`, pricePerRoom, setPricePerRoom],
              [`Min property fee (${currency})`, minFee, setMinFee],
              ["Days / month", daysPerMonth, setDaysPerMonth],
            ] as const
          ).map(([label, val, setter]) => (
            <Input
              key={label}
              label={label}
              type="number"
              min={0}
              value={val}
              onChange={(e) => setter(Math.max(0, Number(e.target.value) || 0))}
              className="font-mono tabular-nums"
            />
          ))}
        </div>

        <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
          <div className="rounded-xl border border-line bg-ivory/70 p-4">
            <div className="text-xs text-muted">Staff hours saved / mo</div>
            <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-navy-950">
              {hoursSaved.toFixed(1)} hrs
            </div>
            <div className="mt-1 font-mono text-[10px] text-muted">
              {requestsPerDay} × {minutesPerRequest} × {shareSavedPct}% / 60 × {daysPerMonth}
            </div>
          </div>

          <div className="rounded-xl border border-line bg-ivory/70 p-4">
            <div className="text-xs text-muted">Labour value / mo</div>
            <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-navy-950">
              {currency} {Math.round(labourValue).toLocaleString()}
            </div>
            <div className="mt-1 font-mono text-[10px] text-muted">
              {hoursSaved.toFixed(1)} hrs × {costPerHour} {currency}
            </div>
          </div>

          <div className="rounded-xl border border-line bg-ivory/70 p-4">
            <div className="text-xs text-muted">Monthly price</div>
            <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-navy-950">
              {currency} {monthlyPrice.toLocaleString()}
            </div>
            <div className="mt-1 font-mono text-[10px] text-muted">
              max({rooms} × {pricePerRoom}, {minFee})
            </div>
          </div>

          <div className="rounded-xl border border-line bg-ivory/70 p-4">
            <div className="text-xs text-muted">Value multiple</div>
            <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-navy-950">
              {monthlyPrice > 0 ? `${multiple.toFixed(2)}x` : "–"}
            </div>
            <div className="mt-1 font-mono text-[10px] text-muted">
              labour value / monthly price
            </div>
          </div>

          <div className="rounded-xl border border-line bg-ivory/70 p-4">
            <div className="text-xs text-muted">Verdict</div>
            <div className="mt-2">
              <Badge tone={verdictTone} className="px-3 py-1 text-xs font-semibold">
                {verdict}
              </Badge>
            </div>
            <div className="mt-2 font-mono text-[10px] text-muted">
              ≥1.5x Strong · ≥1x Marginal
            </div>
          </div>
        </div>
      </Card>

      <Card className="print:shadow-none">
        <h3 className="text-sm font-semibold text-navy-950">Sandbox Measured Reference</h3>
        <div className="mt-3 flex flex-wrap gap-6 text-xs">
          <div>
            <span className="text-muted">Median acknowledge time: </span>
            <span className="font-mono font-semibold tabular-nums text-navy-950">
              {sandboxTiming.medianAckMin !== null ? `${sandboxTiming.medianAckMin} min` : "–"}
            </span>
          </div>
          <div>
            <span className="text-muted">Median completion time: </span>
            <span className="font-mono font-semibold tabular-nums text-navy-950">
              {sandboxTiming.medianCompleteMin !== null
                ? `${sandboxTiming.medianCompleteMin} min`
                : "–"}
            </span>
          </div>
        </div>
        <p className="mt-3 text-xs font-medium text-warning">
          Measured in a sandbox with simulated staff: not evidence of real-world savings. Replace
          with pilot data.
        </p>
      </Card>
    </div>
  );
}
