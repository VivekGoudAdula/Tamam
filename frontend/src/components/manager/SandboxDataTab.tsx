import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "../../lib/api";

const COLLECTIONS = [
  "rooms",
  "guests",
  "reservations",
  "staff",
  "shifts",
  "restaurants",
  "slots",
  "inventory",
] as const;

type CollectionName = (typeof COLLECTIONS)[number];

interface DataSummaryResponse {
  hotel_name: string;
  last_reset: string | null;
  counts: Record<CollectionName, number>;
}

interface PagedDataResponse {
  collection: CollectionName;
  total: number;
  skip: number;
  limit: number;
  items: Record<string, unknown>[];
}

const PAGE_SIZE = 20;
const PII_COLLECTIONS = new Set<CollectionName>(["guests", "reservations", "staff"]);

function formatCellValue(value: unknown): string {
  if (value === null || value === undefined) {
    return "—";
  }
  if (Array.isArray(value)) {
    return value.join(", ");
  }
  if (typeof value === "object") {
    return JSON.stringify(value);
  }
  return String(value);
}

/**
 * Manager Sandbox Data tab with collection count cards, paged tables, and reset modal.
 */
export function SandboxDataTab() {
  const [summary, setSummary] = useState<DataSummaryResponse | null>(null);
  const [activeTab, setActiveTab] = useState<CollectionName>("rooms");
  const [pageData, setPageData] = useState<PagedDataResponse | null>(null);
  const [skip, setSkip] = useState(0);
  const [loadingTable, setLoadingTable] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [revealedRows, setRevealedRows] = useState<Record<string, Record<string, unknown>>>({});

  const loadSummary = useCallback(async () => {
    const data = await apiRequest<DataSummaryResponse>("/manager/data/summary");
    setSummary(data);
  }, []);

  const loadCollection = useCallback(async (collection: CollectionName, offset: number) => {
    setLoadingTable(true);
    try {
      const data = await apiRequest<PagedDataResponse>(
        `/manager/data/${collection}?skip=${offset}&limit=${PAGE_SIZE}`,
      );
      setPageData(data);
    } finally {
      setLoadingTable(false);
    }
  }, []);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  useEffect(() => {
    void loadCollection(activeTab, skip);
  }, [activeTab, skip, loadCollection]);

  function handleSelectTab(collection: CollectionName) {
    setActiveTab(collection);
    setSkip(0);
    setRevealedRows({});
  }

  async function handleReveal(recordId: string) {
    const revealed = await apiRequest<Record<string, unknown>>("/manager/pii/reveal", {
      method: "POST",
      body: JSON.stringify({ collection: activeTab, id: recordId }),
    });
    setRevealedRows((prev) => ({ ...prev, [recordId]: revealed }));
  }

  async function handleConfirmReset() {
    setResetting(true);
    setStatusMessage(null);
    try {
      await apiRequest("/manager/sandbox/reset", { method: "POST" });
      setConfirmOpen(false);
      setSkip(0);
      await loadSummary();
      await loadCollection(activeTab, 0);
      setStatusMessage("Sandbox data reset complete.");
    } finally {
      setResetting(false);
    }
  }

  const columns =
    pageData && pageData.items.length > 0
      ? Object.keys(pageData.items[0]).filter((key) => key !== "id")
      : [];

  const total = pageData?.total ?? 0;
  const startRow = total === 0 ? 0 : skip + 1;
  const endRow = Math.min(skip + PAGE_SIZE, total);

  return (
    <>
      <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold text-white">Sandbox data</h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Last reset:{" "}
              <span className="font-mono text-slate-300">
                {summary?.last_reset ?? "Never"}
              </span>
            </p>
          </div>

          <button
            type="button"
            onClick={() => setConfirmOpen(true)}
            disabled={resetting}
            className="rounded-lg bg-amber-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-amber-500 disabled:opacity-50"
          >
            Reset sandbox data
          </button>
        </div>

        {statusMessage && (
          <p className="mt-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
            {statusMessage}
          </p>
        )}

        <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
          {COLLECTIONS.map((col) => {
            const isSelected = activeTab === col;
            return (
              <button
                key={col}
                type="button"
                onClick={() => handleSelectTab(col)}
                className={`rounded-lg border p-3 text-left transition ${
                  isSelected
                    ? "border-emerald-500 bg-emerald-500/10"
                    : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                }`}
              >
                <div className="text-xs capitalize text-slate-400">{col}</div>
                <div className="mt-1 font-mono text-lg font-semibold text-white">
                  {summary?.counts[col] ?? "—"}
                </div>
              </button>
            );
          })}
        </div>

        <div className="mt-6 flex flex-wrap gap-2 border-b border-slate-800 pb-3">
          {COLLECTIONS.map((col) => (
            <button
              key={col}
              type="button"
              onClick={() => handleSelectTab(col)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium capitalize transition ${
                activeTab === col
                  ? "bg-slate-800 text-white"
                  : "text-slate-400 hover:bg-slate-800/50 hover:text-slate-200"
              }`}
            >
              {col}
            </button>
          ))}
        </div>

        <div className="mt-4 overflow-x-auto">
          {loadingTable ? (
            <p className="py-8 text-center text-sm text-slate-400">Loading {activeTab}...</p>
          ) : !pageData || pageData.items.length === 0 ? (
            <p className="py-8 text-center text-sm text-slate-400">
              No records in {activeTab}. Click &ldquo;Reset sandbox data&rdquo; to seed.
            </p>
          ) : (
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-slate-400">
                  {columns.map((col) => (
                    <th key={col} className="whitespace-nowrap px-3 py-2 font-medium">
                      {col}
                    </th>
                  ))}
                  {PII_COLLECTIONS.has(activeTab) && (
                    <th className="whitespace-nowrap px-3 py-2 font-medium">PII</th>
                  )}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {pageData.items.map((item, idx) => {
                  const rowId = String(item.id ?? idx);
                  const displayRow = revealedRows[rowId] ?? item;
                  const isRevealed = Boolean(revealedRows[rowId]);
                  return (
                    <tr key={rowId} className="hover:bg-slate-950/40">
                      {columns.map((col) => (
                        <td
                          key={col}
                          className="max-w-xs truncate whitespace-nowrap px-3 py-2 font-mono text-slate-200"
                        >
                          {formatCellValue(displayRow[col])}
                        </td>
                      ))}
                      {PII_COLLECTIONS.has(activeTab) && (
                        <td className="whitespace-nowrap px-3 py-2">
                          {isRevealed ? (
                            <span className="text-[11px] text-emerald-400">Revealed</span>
                          ) : (
                            <button
                              type="button"
                              onClick={() => void handleReveal(rowId)}
                              className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:bg-slate-800"
                            >
                              Reveal
                            </button>
                          )}
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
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
              disabled={skip === 0 || loadingTable}
              className="rounded-md border border-slate-700 px-3 py-1.5 text-slate-200 hover:bg-slate-800 disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              onClick={() => setSkip(skip + PAGE_SIZE)}
              disabled={skip + PAGE_SIZE >= total || loadingTable}
              className="rounded-md border border-slate-700 px-3 py-1.5 text-slate-200 hover:bg-slate-800 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      </section>

      {confirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-sm rounded-xl border border-slate-800 bg-slate-900 p-6 shadow-xl">
            <h3 className="text-base font-semibold text-white">Reset sandbox data?</h3>
            <p className="mt-2 text-sm text-slate-400">
              This wipes and recreates all sandbox hotel collections, tasks, and audit events for Al
              Noor Grand Dubai. User accounts are not affected.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmOpen(false)}
                disabled={resetting}
                className="rounded-lg bg-slate-800 px-4 py-2 text-sm font-medium text-slate-200 hover:bg-slate-700"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleConfirmReset()}
                disabled={resetting}
                className="rounded-lg bg-amber-600 px-4 py-2 text-sm font-medium text-white hover:bg-amber-500 disabled:opacity-50"
              >
                {resetting ? "Resetting..." : "Confirm reset"}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
