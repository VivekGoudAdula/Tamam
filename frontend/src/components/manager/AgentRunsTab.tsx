import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "../../lib/api";

interface ToolCallLog {
  name: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown>;
}

interface AgentRunItem {
  id: string;
  guest_first_name: string;
  room: string;
  message: string;
  model: string;
  tool_calls: ToolCallLog[];
  tasks_created: { id: string; title: string }[];
  reply: string;
  latency_ms: number;
  error: string | null;
  fallback_used: boolean;
  created_at: string;
}

interface AgentRunsResponse {
  total: number;
  skip: number;
  limit: number;
  items: AgentRunItem[];
}

const PAGE_SIZE = 20;

/**
 * Manager read-only Agent runs tab showing LLM calls, tool executions, and fallbacks.
 */
export function AgentRunsTab() {
  const [data, setData] = useState<AgentRunsResponse | null>(null);
  const [skip, setSkip] = useState(0);
  const [loading, setLoading] = useState(false);

  const loadRuns = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiRequest<AgentRunsResponse>(
        `/manager/agent-runs?skip=${skip}&limit=${PAGE_SIZE}`,
      );
      setData(res);
    } finally {
      setLoading(false);
    }
  }, [skip]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  const total = data?.total ?? 0;
  const startRow = total === 0 ? 0 : skip + 1;
  const endRow = Math.min(skip + PAGE_SIZE, total);

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold text-white">Agent runs</h2>
        <button
          type="button"
          onClick={() => void loadRuns()}
          disabled={loading}
          className="rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
        >
          Refresh
        </button>
      </div>

      <div className="mt-4 space-y-3">
        {loading ? (
          <p className="py-8 text-center text-sm text-slate-400">Loading agent runs...</p>
        ) : !data || data.items.length === 0 ? (
          <p className="py-8 text-center text-sm text-slate-400">No agent runs recorded yet.</p>
        ) : (
          data.items.map((run) => (
            <article
              key={run.id}
              className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="font-medium text-white">
                    {run.guest_first_name} · Room {run.room}
                  </span>
                  <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                    {run.model}
                  </span>
                  <span className="font-mono text-slate-400">{run.latency_ms} ms</span>
                  {run.fallback_used && (
                    <span className="rounded-full bg-amber-500/20 px-2 py-0.5 text-[10px] font-semibold uppercase text-amber-300">
                      Fallback
                    </span>
                  )}
                </div>
                <span className="font-mono text-slate-400">
                  {new Date(run.created_at).toLocaleString()}
                </span>
              </div>

              <div className="text-slate-300">
                <span className="text-slate-500">Guest: </span>
                {run.message}
              </div>
              <div className="text-slate-300">
                <span className="text-slate-500">Reply: </span>
                {run.reply}
              </div>

              {run.tasks_created.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {run.tasks_created.map((t) => (
                    <span
                      key={t.id}
                      className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] text-emerald-300"
                    >
                      Task: {t.title}
                    </span>
                  ))}
                </div>
              )}

              {run.tool_calls.length > 0 && (
                <div className="space-y-1.5 pt-1">
                  <div className="text-[11px] font-medium text-slate-400">
                    Tool calls ({run.tool_calls.length})
                  </div>
                  {run.tool_calls.map((tc, idx) => (
                    <div
                      key={`${run.id}-tc-${idx}`}
                      className="rounded border border-slate-800 bg-slate-900 p-2 font-mono text-[11px]"
                    >
                      <div className="text-emerald-400">{tc.name}</div>
                      <div className="mt-1 text-slate-400">
                        args: {JSON.stringify(tc.arguments)}
                      </div>
                      <div className="mt-1 break-all text-slate-300">
                        result: {JSON.stringify(tc.result)}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {run.error && (
                <p className="rounded border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-[11px] text-rose-300">
                  Error: {run.error}
                </p>
              )}
            </article>
          ))
        )}
      </div>

      <div className="mt-4 flex items-center justify-between text-xs text-slate-400">
        <span>
          Showing {startRow}–{endRow} of {total}
        </span>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setSkip(Math.max(0, skip - PAGE_SIZE))}
            disabled={skip === 0 || loading}
            className="rounded-md border border-slate-700 px-3 py-1.5 text-slate-200 hover:bg-slate-800 disabled:opacity-40"
          >
            Previous
          </button>
          <button
            type="button"
            onClick={() => setSkip(skip + PAGE_SIZE)}
            disabled={skip + PAGE_SIZE >= total || loading}
            className="rounded-md border border-slate-700 px-3 py-1.5 text-slate-200 hover:bg-slate-800 disabled:opacity-40"
          >
            Next
          </button>
        </div>
      </div>
    </section>
  );
}
