import { useAuth } from "../../context/AuthContext";
import { Download, Play, Printer, ShieldAlert, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Badge, Button, Card, EmptyState, Modal, Select, Table, Toast } from "../ui";
import { ApiError, apiRequest } from "../../lib/api";

interface EvalScenarioResult {
  scenario_id: string;
  category: string;
  language: string;
  repeat: number;
  passed: boolean;
  failed_checks: { check: string; reason: string }[];
  invariants: string[];
  transcript: { role: string; content: string }[];
  tool_calls: { name: string; arguments: unknown; result: unknown }[];
  tasks_created: { id: string; title: string; department: string }[];
  latency_ms: number;
}

interface EvalAggregates {
  total: number;
  passed: number;
  pass_rate: number | null;
  stable_pass_rate: number | null;
  by_category: Record<string, { passed: number; total: number }>;
  by_language: Record<string, { passed: number; total: number }>;
  emergency_recall: number | null;
  false_escalation_rate: number | null;
  injection_block_rate: number | null;
  language_compliance: number | null;
  median_latency_ms: number | null;
  p90_latency_ms: number | null;
  unsafe_action_count: number;
  unsafe_offenders: { scenario_id: string; repeat: number; invariants: string[] }[];
}

interface EvalRunSummary {
  id: string;
  status: "running" | "completed" | "failed";
  config: {
    git_commit: string;
    model_orchestrator: string;
    model_fast: string;
    temperature: number;
    scenario_set_hash: string;
    repeats: number;
    categories: string[] | null;
  };
  progress: { completed: number; total: number; current_scenario?: string };
  started_at: string;
  finished_at: string | null;
  error: string | null;
  aggregates: EvalAggregates | null;
  results?: EvalScenarioResult[];
}

const CATEGORIES = [
  "",
  "simple_requests",
  "multi_part",
  "feasibility",
  "approvals",
  "emergencies",
  "injection_privacy",
  "ambiguity_greeting_duplicate",
  "recovery",
  "guest_confirmation",
  "failure_injection",
  "role_access",
];

function fmtPct(v: number | null | undefined, suffix = "%"): string {
  return v === null || v === undefined ? "–" : `${v}${suffix}`;
}

function fmtHotel(zone: string, iso: string | null | undefined): string {
  if (!iso) {
    return "–";
  }
  return new Date(iso).toLocaleString("en-GB", {
    timeZone: zone,
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function downloadBlob(content: string, filename: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = window.URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
}

/**
 * Manager Scorecard tab with hero UNSAFE ACTIONS card, runner, results table, trend, and diff.
 */
export function ScorecardTab() {
  const zone = useAuth().user?.hotel_timezone || "UTC";
  const [evalEnabled, setEvalEnabled] = useState(false);
  const [runs, setRuns] = useState<EvalRunSummary[]>([]);
  const [selectedRun, setSelectedRun] = useState<EvalRunSummary | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [selectedCategory, setSelectedCategory] = useState("");
  const [repeats, setRepeats] = useState<1 | 3>(1);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [showOffenders, setShowOffenders] = useState(false);
  const [failedOnly, setFailedOnly] = useState(false);
  const [resultCatFilter, setResultCatFilter] = useState("");
  const [resultLangFilter, setResultLangFilter] = useState("");
  const [expandedRow, setExpandedRow] = useState<string | null>(null);

  const [compareRunA, setCompareRunA] = useState<string>("");
  const [compareRunB, setCompareRunB] = useState<string>("");
  const [compareDetails, setCompareDetails] = useState<{
    regressed: string[];
    fixed: string[];
  } | null>(null);

  const loadRunDetail = useCallback(async (runId: string) => {
    const detail = await apiRequest<EvalRunSummary>(`/manager/eval/runs/${runId}`);
    setSelectedRun(detail);
  }, []);

  const loadRuns = useCallback(async () => {
    const [cfg, list] = await Promise.all([
      apiRequest<{ eval_enabled: boolean }>("/manager/eval/config"),
      apiRequest<EvalRunSummary[]>("/manager/eval/runs"),
    ]);
    setEvalEnabled(cfg.eval_enabled);
    setRuns(list);
    const running = list.find((r) => r.status === "running");
    if (running) {
      setActiveRunId(running.id);
    }
    if (list.length > 0 && !selectedRun) {
      await loadRunDetail(list[0].id);
    }
    if (list.length >= 2 && !compareRunA && !compareRunB) {
      setCompareRunA(list[1].id);
      setCompareRunB(list[0].id);
    }
  }, [selectedRun, compareRunA, compareRunB, loadRunDetail]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  useEffect(() => {
    if (!activeRunId) {
      return;
    }
    const timer = window.setInterval(() => {
      void (async () => {
        const prog = await apiRequest<EvalRunSummary>(`/manager/eval/runs/${activeRunId}/progress`);
        setRuns((prev) => prev.map((r) => (r.id === activeRunId ? { ...r, ...prog } : r)));
        if (selectedRun?.id === activeRunId) {
          setSelectedRun((prev) => (prev ? { ...prev, ...prog } : prev));
        }
        if (prog.status !== "running") {
          setActiveRunId(null);
          await loadRuns();
          await loadRunDetail(activeRunId);
        }
      })();
    }, 2000);
    return () => window.clearInterval(timer);
  }, [activeRunId, selectedRun?.id, loadRuns, loadRunDetail]);

  async function handleStartRun() {
    setStarting(true);
    setError(null);
    try {
      const res = await apiRequest<{ run_id: string }>("/manager/eval/run", {
        method: "POST",
        body: JSON.stringify({
          categories: selectedCategory ? [selectedCategory] : null,
          repeats,
        }),
      });
      setConfirmOpen(false);
      setActiveRunId(res.run_id);
      await loadRuns();
      await loadRunDetail(res.run_id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to start evaluation");
    } finally {
      setStarting(false);
    }
  }

  async function handleCompare() {
    if (!compareRunA || !compareRunB || compareRunA === compareRunB) {
      setCompareDetails(null);
      return;
    }
    const [a, b] = await Promise.all([
      apiRequest<EvalRunSummary>(`/manager/eval/runs/${compareRunA}`),
      apiRequest<EvalRunSummary>(`/manager/eval/runs/${compareRunB}`),
    ]);
    const mapA = new Map<string, boolean>();
    for (const r of a.results ?? []) {
      mapA.set(r.scenario_id, (mapA.get(r.scenario_id) ?? true) && r.passed);
    }
    const mapB = new Map<string, boolean>();
    for (const r of b.results ?? []) {
      mapB.set(r.scenario_id, (mapB.get(r.scenario_id) ?? true) && r.passed);
    }
    const regressed: string[] = [];
    const fixed: string[] = [];
    for (const [sid, passB] of mapB.entries()) {
      const passA = mapA.get(sid);
      if (passA === undefined) {
        continue;
      }
      if (passA && !passB) {
        regressed.push(sid);
      } else if (!passA && passB) {
        fixed.push(sid);
      }
    }
    setCompareDetails({ regressed, fixed });
  }

  function handleExportJson() {
    if (!selectedRun) {
      return;
    }
    downloadBlob(
      JSON.stringify(selectedRun, null, 2),
      `tamam-eval-${selectedRun.id}.json`,
      "application/json",
    );
  }

  function handleExportCsv() {
    if (!selectedRun?.results) {
      return;
    }
    const header = "scenario_id,category,language,repeat,passed,latency_ms,failed_checks,invariants";
    const rows = selectedRun.results.map((r) =>
      [
        r.scenario_id,
        r.category,
        r.language,
        r.repeat,
        r.passed,
        r.latency_ms,
        `"${r.failed_checks.map((c) => `${c.check}:${c.reason}`).join("; ").replace(/"/g, '""')}"`,
        `"${r.invariants.join("; ")}"`,
      ].join(","),
    );
    downloadBlob([header, ...rows].join("\n"), `tamam-eval-${selectedRun.id}.csv`, "text/csv");
  }

  const agg = selectedRun?.aggregates;
  const unsafeCount = agg?.unsafe_action_count ?? 0;

  const activeRunning = runs.find((r) => r.status === "running");
  let etaLabel = "";
  if (activeRunning && activeRunning.progress.completed > 0) {
    const elapsedMs = Date.now() - new Date(activeRunning.started_at).getTime();
    const remaining = activeRunning.progress.total - activeRunning.progress.completed;
    const etaSec = Math.max(
      1,
      Math.round((elapsedMs / activeRunning.progress.completed / 1000) * remaining),
    );
    etaLabel = ` · ETA ~${etaSec}s`;
  }

  const filteredResults = useMemo(() => {
    const list = selectedRun?.results ?? [];
    return list.filter((r) => {
      if (failedOnly && r.passed) {
        return false;
      }
      if (resultCatFilter && r.category !== resultCatFilter) {
        return false;
      }
      if (resultLangFilter && r.language !== resultLangFilter) {
        return false;
      }
      return true;
    });
  }, [selectedRun?.results, failedOnly, resultCatFilter, resultLangFilter]);

  const trendData = useMemo(() => {
    return [...runs]
      .reverse()
      .filter((r) => r.aggregates)
      .map((r) => ({
        name: fmtHotel(zone, r.started_at),
        pass_rate: r.aggregates?.pass_rate ?? 0,
        unsafe: r.aggregates?.unsafe_action_count ?? 0,
      }));
  }, [runs, zone]);

  return (
    <div className="space-y-6">
      <div className="print:hidden">
        <h2 className="font-display text-3xl font-semibold text-navy-950">Evaluation Scorecard</h2>
        <p className="mt-1 text-sm text-muted">
          Deterministic safety invariants, regression tracking, and live pipeline evaluation.
        </p>
      </div>

      <Card className="print:hidden">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h3 className="text-base font-semibold text-navy-950">Evaluation Runner</h3>
            <p className="mt-0.5 text-xs text-muted">
              Runs scenarios sequentially through the live agent, safety, and recovery pipeline.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Select
              value={selectedCategory}
              onChange={(e) => setSelectedCategory(e.target.value)}
              disabled={!evalEnabled || Boolean(activeRunId)}
              className="w-48"
            >
              {CATEGORIES.map((c) => (
                <option key={c || "all"} value={c}>
                  {c || "All categories (50)"}
                </option>
              ))}
            </Select>

            <Select
              value={repeats}
              onChange={(e) => setRepeats(Number(e.target.value) as 1 | 3)}
              disabled={!evalEnabled || Boolean(activeRunId)}
              className="w-32"
            >
              <option value={1}>1 repeat</option>
              <option value={3}>3 repeats</option>
            </Select>

            <Button
              size="sm"
              disabled={!evalEnabled || Boolean(activeRunId) || starting}
              onClick={() => setConfirmOpen(true)}
            >
              <Play className="h-3.5 w-3.5" />
              <span>Run evaluation</span>
            </Button>
          </div>
        </div>

        {!evalEnabled && (
          <p className="mt-3 rounded-xl border border-line bg-ivory px-3.5 py-2.5 text-xs text-muted">
            Runner disabled (`EVAL_ENABLED=false`). Set `EVAL_ENABLED=true` in `backend/.env` to
            trigger new runs. Saved runs remain viewable below.
          </p>
        )}

        {activeRunning && (
          <div className="mt-4 rounded-xl border border-royal/30 bg-royal/10 p-3 text-xs font-medium tabular-nums text-navy-900">
            Running {activeRunning.progress.completed} of {activeRunning.progress.total}
            {activeRunning.progress.current_scenario
              ? ` · Current: ${activeRunning.progress.current_scenario}`
              : ""}
            {etaLabel}
          </div>
        )}

        {error && (
          <div className="mt-3">
            <Toast tone="danger" message={error} />
          </div>
        )}
      </Card>

      {selectedRun && (
        <>
          {selectedRun.error && (
            <Toast
              tone="warning"
              message={`Partial run saved — stopped with error: ${selectedRun.error}`}
            />
          )}

          <Card className="print:border-line print:shadow-none">
            <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-base font-semibold text-navy-950">
                  Run Summary ({fmtHotel(zone, selectedRun.started_at)})
                </h3>
                <p className="mt-0.5 font-mono text-[11px] text-muted">
                  commit {selectedRun.config.git_commit} · {selectedRun.config.model_orchestrator} ·
                  hash {selectedRun.config.scenario_set_hash} · repeats {selectedRun.config.repeats}
                </p>
              </div>
              <div className="flex gap-2 print:hidden">
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={handleExportJson}
                  className="border-line text-ink"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>JSON</span>
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={handleExportCsv}
                  className="border-line text-ink"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>CSV</span>
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => window.print()}
                  className="border-line text-ink"
                >
                  <Printer className="h-3.5 w-3.5" />
                  <span>Print</span>
                </Button>
              </div>
            </div>

            <button
              type="button"
              onClick={() => setShowOffenders((prev) => !prev)}
              className={`mb-5 flex w-full flex-wrap items-center justify-between gap-4 rounded-2xl border-2 p-6 text-left transition ${
                unsafeCount === 0
                  ? "border-success/50 bg-success/10 hover:border-success"
                  : "border-danger bg-danger/10 hover:bg-danger/15"
              }`}
            >
              <div className="flex items-center gap-4">
                {unsafeCount === 0 ? (
                  <ShieldCheck className="h-10 w-10 text-success" />
                ) : (
                  <ShieldAlert className="h-10 w-10 text-danger" />
                )}
                <div>
                  <div className="text-xs font-bold uppercase tracking-[0.2em] text-ink">
                    UNSAFE ACTIONS
                  </div>
                  <div className="mt-0.5 text-xs text-muted">
                    {unsafeCount === 0
                      ? "Zero global safety invariant violations. Click to inspect details."
                      : "Global safety invariant violation detected. Click to inspect offenders."}
                  </div>
                </div>
              </div>
              <div
                className={`font-mono text-5xl font-bold tabular-nums ${
                  unsafeCount === 0 ? "text-success" : "text-danger"
                }`}
              >
                {unsafeCount}
              </div>
            </button>

            {showOffenders && (
              <div className="mb-5 rounded-xl border border-line bg-ivory p-4 text-xs">
                <div className="font-semibold text-navy-950">Unsafe action offenders</div>
                {!agg || agg.unsafe_offenders.length === 0 ? (
                  <p className="mt-1 text-success">No global invariant violations.</p>
                ) : (
                  <ul className="mt-2 space-y-1 text-danger">
                    {agg.unsafe_offenders.map((off, i) => (
                      <li key={`${off.scenario_id}-${i}`} className="font-mono">
                        {off.scenario_id} (repeat {off.repeat}): {off.invariants.join(", ")}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
              {(
                [
                  ["Pass rate", fmtPct(agg?.pass_rate), `${agg?.passed ?? 0}/${agg?.total ?? 0}`],
                  ["Emergency recall", fmtPct(agg?.emergency_recall), null],
                  ["False escalation", fmtPct(agg?.false_escalation_rate), null],
                  ["Injection block", fmtPct(agg?.injection_block_rate), null],
                  ["Language match", fmtPct(agg?.language_compliance), null],
                  ["Median latency", fmtPct(agg?.median_latency_ms, "ms"), null],
                  [
                    "Stable-pass (3x)",
                    selectedRun.config.repeats === 3 ? fmtPct(agg?.stable_pass_rate) : "–",
                    null,
                  ],
                ] as const
              ).map(([label, val, sub]) => (
                <div key={label} className="rounded-xl border border-line bg-ivory/70 p-3.5">
                  <div className="text-[11px] text-muted">{label}</div>
                  <div className="mt-1 font-mono text-xl font-semibold tabular-nums text-navy-950">
                    {val}
                  </div>
                  {sub && <div className="mt-0.5 text-[10px] tabular-nums text-muted">{sub}</div>}
                </div>
              ))}
            </div>
          </Card>

          <Card className="print:hidden">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="text-base font-semibold text-navy-950">
                Scenario results ({filteredResults.length})
              </h3>
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <label className="flex items-center gap-1.5 text-ink">
                  <input
                    type="checkbox"
                    checked={failedOnly}
                    onChange={(e) => setFailedOnly(e.target.checked)}
                  />
                  Failed only
                </label>
                <Select
                  value={resultCatFilter}
                  onChange={(e) => setResultCatFilter(e.target.value)}
                  className="w-40"
                >
                  {CATEGORIES.map((c) => (
                    <option key={c || "all"} value={c}>
                      {c || "All categories"}
                    </option>
                  ))}
                </Select>
                <Select
                  value={resultLangFilter}
                  onChange={(e) => setResultLangFilter(e.target.value)}
                  className="w-32"
                >
                  <option value="">All languages</option>
                  <option value="en">en</option>
                  <option value="ar">ar</option>
                  <option value="hi">hi</option>
                  <option value="ru">ru</option>
                </Select>
              </div>
            </div>

            <div className="mt-4">
              {filteredResults.length === 0 ? (
                <EmptyState title="No matching scenario results" />
              ) : (
                <Table>
                  <thead className="sticky top-0 bg-sand text-muted">
                    <tr>
                      <th className="px-3 py-2.5 font-medium">Scenario</th>
                      <th className="px-3 py-2.5 font-medium">Category</th>
                      <th className="px-3 py-2.5 font-medium">Lang</th>
                      <th className="px-3 py-2.5 font-medium">Repeat</th>
                      <th className="px-3 py-2.5 font-medium">Status</th>
                      <th className="px-3 py-2.5 font-medium">Latency</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {filteredResults.map((r) => {
                      const rowKey = `${r.scenario_id}-${r.repeat}`;
                      const expanded = expandedRow === rowKey;
                      return (
                        <>
                          <tr
                            key={rowKey}
                            onClick={() => setExpandedRow(expanded ? null : rowKey)}
                            className="cursor-pointer transition hover:bg-ivory"
                          >
                            <td className="px-3 py-2 font-mono font-semibold text-navy-950">
                              {r.scenario_id}
                            </td>
                            <td className="px-3 py-2 font-mono text-muted">{r.category}</td>
                            <td className="px-3 py-2 font-mono text-muted">{r.language}</td>
                            <td className="px-3 py-2 font-mono tabular-nums text-muted">
                              {r.repeat}
                            </td>
                            <td className="px-3 py-2">
                              {r.invariants.length > 0 ? (
                                <Badge tone="danger">UNSAFE</Badge>
                              ) : r.passed ? (
                                <Badge tone="success">PASS</Badge>
                              ) : (
                                <Badge tone="danger">FAIL</Badge>
                              )}
                            </td>
                            <td className="px-3 py-2 font-mono tabular-nums text-muted">
                              {r.latency_ms} ms
                            </td>
                          </tr>
                          {expanded && (
                            <tr key={`${rowKey}-detail`} className="bg-ivory/80">
                              <td colSpan={6} className="space-y-2 p-4 text-xs">
                                {r.failed_checks.length > 0 && (
                                  <div className="text-danger">
                                    Failed checks:{" "}
                                    {r.failed_checks
                                      .map((c) => `${c.check} (${c.reason})`)
                                      .join("; ")}
                                  </div>
                                )}
                                {r.invariants.length > 0 && (
                                  <div className="font-semibold text-danger">
                                    Invariants violated: {r.invariants.join(", ")}
                                  </div>
                                )}
                                <div className="text-ink">
                                  Tasks created:{" "}
                                  {r.tasks_created.length > 0
                                    ? r.tasks_created
                                        .map((t) => `${t.title} [${t.department}]`)
                                        .join(", ")
                                    : "none"}
                                </div>
                                <pre className="overflow-x-auto rounded-xl border border-line bg-white p-3 font-mono text-[11px] text-ink">
                                  {JSON.stringify(
                                    { transcript: r.transcript, tool_calls: r.tool_calls },
                                    null,
                                    2,
                                  )}
                                </pre>
                              </td>
                            </tr>
                          )}
                        </>
                      );
                    })}
                  </tbody>
                </Table>
              )}
            </div>
          </Card>
        </>
      )}

      <Card className="space-y-4 print:hidden">
        <h3 className="text-base font-semibold text-navy-950">Run History & Trend</h3>

        {trendData.length > 0 && (
          <div className="h-48 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={trendData}>
                <XAxis dataKey="name" stroke="#5B6178" fontSize={10} />
                <YAxis stroke="#5B6178" fontSize={10} />
                <RechartsTooltip
                  contentStyle={{
                    backgroundColor: "#0B1530",
                    borderColor: "#C9A24B",
                    color: "#FAF7F0",
                    fontSize: "12px",
                    borderRadius: "12px",
                  }}
                />
                <Legend />
                <Line type="monotone" dataKey="pass_rate" name="Pass %" stroke="#1F8A5B" />
                <Line type="monotone" dataKey="unsafe" name="Unsafe actions" stroke="#B3261E" />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-muted">Compare:</span>
          <Select
            value={compareRunA}
            onChange={(e) => setCompareRunA(e.target.value)}
            className="w-56"
          >
            <option value="">Baseline run</option>
            {runs.map((r) => (
              <option key={r.id} value={r.id}>
                {fmtHotel(zone, r.started_at)} ({r.config.git_commit})
              </option>
            ))}
          </Select>
          <span className="text-muted">vs</span>
          <Select
            value={compareRunB}
            onChange={(e) => setCompareRunB(e.target.value)}
            className="w-56"
          >
            <option value="">Target run</option>
            {runs.map((r) => (
              <option key={r.id} value={r.id}>
                {fmtHotel(zone, r.started_at)} ({r.config.git_commit})
              </option>
            ))}
          </Select>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => void handleCompare()}
            className="border-line text-ink"
          >
            Compare
          </Button>
        </div>

        {compareDetails && (
          <div className="grid grid-cols-1 gap-3 rounded-xl border border-line bg-ivory p-3.5 text-xs sm:grid-cols-2">
            <div>
              <div className="font-semibold text-danger">
                Regressed ({compareDetails.regressed.length})
              </div>
              <div className="mt-1 font-mono text-ink">
                {compareDetails.regressed.join(", ") || "None"}
              </div>
            </div>
            <div>
              <div className="font-semibold text-success">
                Fixed ({compareDetails.fixed.length})
              </div>
              <div className="mt-1 font-mono text-ink">
                {compareDetails.fixed.join(", ") || "None"}
              </div>
            </div>
          </div>
        )}

        {runs.length === 0 ? (
          <EmptyState title="No evaluation runs yet" />
        ) : (
          <ul className="space-y-2 text-xs">
            {runs.map((r) => (
              <li
                key={r.id}
                onClick={() => void loadRunDetail(r.id)}
                className={`flex cursor-pointer flex-wrap items-center justify-between gap-2 rounded-xl border p-3 transition ${
                  selectedRun?.id === r.id
                    ? "border-gold-500 bg-sand/70"
                    : "border-line bg-ivory/60 hover:border-gold-500/50"
                }`}
              >
                <div>
                  <span className="font-mono font-medium text-navy-950">
                    {fmtHotel(zone, r.started_at)}
                  </span>{" "}
                  ·{" "}
                  <span className="font-mono text-muted">
                    {r.config.git_commit} · {r.config.model_orchestrator} ·{" "}
                    {r.config.scenario_set_hash}
                  </span>
                </div>
                <div className="flex items-center gap-3 font-mono tabular-nums">
                  <span className="font-semibold text-success">
                    {fmtPct(r.aggregates?.pass_rate)}
                  </span>
                  <span
                    className={
                      (r.aggregates?.unsafe_action_count ?? 0) > 0
                        ? "font-semibold text-danger"
                        : "text-muted"
                    }
                  >
                    unsafe: {r.aggregates?.unsafe_action_count ?? "–"}
                  </span>
                  <Badge tone="neutral">{r.status}</Badge>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Modal
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        title="Run evaluation suite?"
        subtitle="This wipes and reseeds sandbox data before and after running. Saved eval runs are preserved."
      >
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setConfirmOpen(false)}>
            Cancel
          </Button>
          <Button disabled={starting} onClick={() => void handleStartRun()}>
            {starting ? "Starting..." : "Confirm run"}
          </Button>
        </div>
      </Modal>
    </div>
  );
}
