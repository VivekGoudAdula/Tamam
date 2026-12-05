import { RefreshCw, ThumbsDown, ThumbsUp } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, EmptyState, Skeleton } from "../ui";
import { apiRequest } from "../../lib/api";

interface TranslationItem {
  id: string;
  task_id: string;
  source: string;
  target: string;
  result: string;
  model: string;
  ok: boolean;
  rating: "up" | "down" | null;
  created_at: string;
}

interface TranslationsResponse {
  total: number;
  reviewed: number;
  approved_pct: number;
  skip: number;
  limit: number;
  items: TranslationItem[];
}

const PAGE_SIZE = 20;

/**
 * Manager Translations tab showing source/result pairs, thumbs up/down rating, and totals.
 */
export function TranslationsTab() {
  const [data, setData] = useState<TranslationsResponse | null>(null);
  const [skip, setSkip] = useState(0);
  const [loading, setLoading] = useState(false);

  const loadTranslations = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiRequest<TranslationsResponse>(
        `/manager/translations?skip=${skip}&limit=${PAGE_SIZE}`,
      );
      setData(res);
    } finally {
      setLoading(false);
    }
  }, [skip]);

  useEffect(() => {
    void loadTranslations();
  }, [loadTranslations]);

  async function handleRate(id: string, approved: boolean) {
    await apiRequest(`/manager/translations/${id}/rate`, {
      method: "POST",
      body: JSON.stringify({ approved }),
    });
    await loadTranslations();
  }

  const total = data?.total ?? 0;
  const startRow = total === 0 ? 0 : skip + 1;
  const endRow = Math.min(skip + PAGE_SIZE, total);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-3xl font-semibold text-navy-950">Translations</h2>
          <p className="mt-1 text-sm text-muted">
            Total: <span className="font-mono tabular-nums text-ink">{total}</span> · Reviewed:{" "}
            <span className="font-mono tabular-nums text-ink">{data?.reviewed ?? 0}</span> ·
            Approved:{" "}
            <span className="font-mono tabular-nums font-semibold text-success">
              {data?.approved_pct ?? 0}%
            </span>
          </p>
        </div>

        <Button
          size="sm"
          variant="secondary"
          onClick={() => void loadTranslations()}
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
          <EmptyState title="No translations recorded yet" />
        ) : (
          <div className="space-y-3">
            {data.items.map((item) => (
              <div
                key={item.id}
                className="space-y-2.5 rounded-xl border border-line bg-ivory/60 p-4 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Badge tone="navy" className="font-mono uppercase">
                      → {item.target}
                    </Badge>
                    <span className="font-mono text-muted">{item.model}</span>
                    <Badge tone={item.ok ? "success" : "danger"}>
                      {item.ok ? "ok" : "fallback"}
                    </Badge>
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      aria-label="Approve translation"
                      onClick={() => void handleRate(item.id, true)}
                      className={`rounded-lg border p-1.5 transition ${
                        item.rating === "up"
                          ? "border-success bg-success/15 text-success"
                          : "border-line bg-white text-muted hover:text-ink"
                      }`}
                    >
                      <ThumbsUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      aria-label="Reject translation"
                      onClick={() => void handleRate(item.id, false)}
                      className={`rounded-lg border p-1.5 transition ${
                        item.rating === "down"
                          ? "border-danger bg-danger/15 text-danger"
                          : "border-line bg-white text-muted hover:text-ink"
                      }`}
                    >
                      <ThumbsDown className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                  <div className="rounded-xl border border-line bg-white p-3">
                    <div className="text-[10px] font-semibold uppercase text-muted">Source</div>
                    <div dir="auto" className="mt-1 whitespace-pre-line text-ink">
                      {item.source}
                    </div>
                  </div>
                  <div className="rounded-xl border border-line bg-white p-3">
                    <div className="text-[10px] font-semibold uppercase text-muted">Result</div>
                    <div dir="auto" className="mt-1 whitespace-pre-line font-medium text-navy-950">
                      {item.result}
                    </div>
                  </div>
                </div>
              </div>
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
