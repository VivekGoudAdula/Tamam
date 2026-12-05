import { useCallback, useEffect, useState } from "react";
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
    <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-white">Translations</h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Total: <span className="font-mono text-slate-200">{total}</span> · Reviewed:{" "}
            <span className="font-mono text-slate-200">{data?.reviewed ?? 0}</span> · Approved:{" "}
            <span className="font-mono text-emerald-400">{data?.approved_pct ?? 0}%</span>
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadTranslations()}
          disabled={loading}
          className="rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
        >
          Refresh
        </button>
      </div>

      <div className="mt-4 space-y-3">
        {loading ? (
          <p className="py-8 text-center text-sm text-slate-400">Loading translations...</p>
        ) : !data || data.items.length === 0 ? (
          <p className="py-8 text-center text-sm text-slate-400">No translations recorded yet.</p>
        ) : (
          data.items.map((item) => (
            <div
              key={item.id}
              className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="rounded bg-slate-800 px-2 py-0.5 font-mono uppercase text-slate-200">
                    → {item.target}
                  </span>
                  <span className="font-mono text-slate-400">{item.model}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                      item.ok
                        ? "bg-emerald-500/20 text-emerald-300"
                        : "bg-rose-500/20 text-rose-300"
                    }`}
                  >
                    {item.ok ? "ok" : "fallback"}
                  </span>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleRate(item.id, true)}
                    className={`rounded border px-2.5 py-1 text-xs ${
                      item.rating === "up"
                        ? "border-emerald-500 bg-emerald-500/20 text-emerald-300"
                        : "border-slate-700 text-slate-300 hover:bg-slate-800"
                    }`}
                  >
                    👍
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleRate(item.id, false)}
                    className={`rounded border px-2.5 py-1 text-xs ${
                      item.rating === "down"
                        ? "border-rose-500 bg-rose-500/20 text-rose-300"
                        : "border-slate-700 text-slate-300 hover:bg-slate-800"
                    }`}
                  >
                    👎
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                <div className="rounded border border-slate-800 bg-slate-900/60 p-2.5">
                  <div className="text-[10px] uppercase text-slate-500">Source</div>
                  <div dir="auto" className="mt-1 whitespace-pre-line text-slate-300">
                    {item.source}
                  </div>
                </div>
                <div className="rounded border border-slate-800 bg-slate-900/60 p-2.5">
                  <div className="text-[10px] uppercase text-slate-500">Result</div>
                  <div dir="auto" className="mt-1 whitespace-pre-line text-slate-100">
                    {item.result}
                  </div>
                </div>
              </div>
            </div>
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
