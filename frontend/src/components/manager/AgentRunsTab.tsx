import { useAuth } from "../../context/AuthContext";
import { RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, EmptyState, Skeleton } from "../ui";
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
  error_type?: string | null;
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
  const zone = useAuth().user?.hotel_timezone || "UTC";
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
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-3xl font-semibold text-navy-950">Agent Runs</h2>
          <p className="mt-1 text-sm text-muted">
            Inspect model invocations, sequential tool calls, latency, and safety fallbacks.
          </p>
        </div>

        <Button
          size="sm"
          variant="secondary"
          onClick={() => void loadRuns()}
          disabled={loading}
          className="border-line text-ink"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          <span>Refresh</span>
        </Button>
      </div>

      <Card>
        {loading ? (
          <div className="space-y-3">
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-24 w-full" />
          </div>
        ) : !data || data.items.length === 0 ? (
          <EmptyState title="No agent runs recorded yet" />
        ) : (
          <div className="space-y-3">
            {data.items.map((run) => (
              <article
                key={run.id}
                className="space-y-2.5 rounded-xl border border-line bg-ivory/60 p-4 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-navy-950">
                      {run.guest_first_name} · Room {run.room}
                    </span>
                    <Badge tone="navy" className="font-mono">
                      {run.model}
                    </Badge>
                    <span className="font-mono tabular-nums text-muted">{run.latency_ms} ms</span>
                    {run.error_type && <Badge tone="danger">{run.error_type}</Badge>}
                    {run.fallback_used && <Badge tone="warning">Fallback</Badge>}
                  </div>
                  <span className="font-mono tabular-nums text-muted">
                    {new Date(run.created_at).toLocaleString("en-GB", {
                      timeZone: zone,
                    })}
                  </span>
                </div>

                <div className="text-ink">
                  <span className="font-medium text-muted">Guest: </span>
                  {run.message}
                </div>
                <div className="text-ink">
                  <span className="font-medium text-muted">Reply: </span>
                  {run.reply}
                </div>

                {run.tasks_created.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {run.tasks_created.map((t) => (
                      <Badge key={t.id} tone="success">
                        Task: {t.title}
                      </Badge>
                    ))}
                  </div>
                )}

                {run.tool_calls.length > 0 && (
                  <div className="space-y-1.5 pt-1">
                    <div className="text-[11px] font-medium text-muted">
                      Tool calls ({run.tool_calls.length})
                    </div>
                    {run.tool_calls.map((tc, idx) => (
                      <div
                        key={`${run.id}-tc-${idx}`}
                        className="rounded-xl border border-line bg-white p-2.5 font-mono text-[11px]"
                      >
                        <div className="font-semibold text-navy-900">{tc.name}</div>
                        <div className="mt-1 text-muted">
                          args: {JSON.stringify(tc.arguments)}
                        </div>
                        <div className="mt-1 break-all text-ink">
                          result: {JSON.stringify(tc.result)}
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {run.error && (
                  <p className="rounded-lg border border-danger/30 bg-danger/10 px-2.5 py-1 text-[11px] text-danger">
                    Error: {run.error}
                  </p>
                )}
              </article>
            ))}
          </div>
        )}

        <div className="mt-4 flex items-center justify-between text-xs text-muted">
          <span className="tabular-nums">
            Showing {startRow}–{endRow} of {total}
          </span>
          <div className="flex gap-2">
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setSkip(Math.max(0, skip - PAGE_SIZE))}
              disabled={skip === 0 || loading}
              className="border-line text-ink"
            >
              Previous
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setSkip(skip + PAGE_SIZE)}
              disabled={skip + PAGE_SIZE >= total || loading}
              className="border-line text-ink"
            >
              Next
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
}
