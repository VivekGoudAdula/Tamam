import { useAuth } from "../../context/AuthContext";
import { Eye, RotateCcw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, EmptyState, Modal, Skeleton, Table, Toast } from "../ui";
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
 * Manager Sandbox Data tab with collection count cards, masked PII reveal, and reset modal.
 */
export function SandboxDataTab() {
  const { user } = useAuth();
  const zone = user?.hotel_timezone || "UTC";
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
      setRevealedRows({});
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
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-3xl font-semibold text-navy-950">Sandbox Data</h2>
          <p className="mt-1 text-sm text-muted">
            Deterministic synthetic hotel data for {user?.hotel_name || "this hotel"}. Last reset:{" "}
            <span className="font-mono tabular-nums text-ink">
              {summary?.last_reset
                ? new Date(summary.last_reset).toLocaleString("en-GB", {
                    timeZone: zone,
                  })
                : "Never"}
            </span>
          </p>
        </div>

        <Button
          size="sm"
          disabled={resetting}
          onClick={() => setConfirmOpen(true)}
        >
          <RotateCcw className="h-3.5 w-3.5" />
          <span>Reset sandbox data</span>
        </Button>
      </div>

      {statusMessage && <Toast tone="success" message={statusMessage} />}

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
        {COLLECTIONS.map((col) => {
          const isSelected = activeTab === col;
          return (
            <button
              key={col}
              type="button"
              onClick={() => handleSelectTab(col)}
              className={`rounded-2xl border p-3.5 text-left transition ${
                isSelected
                  ? "border-gold-500 bg-navy-900 text-ivory shadow-royal"
                  : "border-line bg-white text-ink hover:border-gold-500/60"
              }`}
            >
              <div className={`text-xs capitalize ${isSelected ? "text-gold-300" : "text-muted"}`}>
                {col}
              </div>
              <div className="mt-1 font-mono text-xl font-semibold tabular-nums">
                {summary?.counts[col] ?? "—"}
              </div>
            </button>
          );
        })}
      </div>

      <Card>
        {loadingTable ? (
          <div className="space-y-2">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : !pageData || pageData.items.length === 0 ? (
          <EmptyState
            title={`No records in ${activeTab}`}
            description='Click "Reset sandbox data" to populate synthetic hotel records.'
          />
        ) : (
          <Table>
            <thead className="sticky top-0 bg-sand text-muted">
              <tr>
                {columns.map((col) => (
                  <th key={col} className="whitespace-nowrap px-3 py-2.5 font-medium">
                    {col}
                  </th>
                ))}
                {PII_COLLECTIONS.has(activeTab) && (
                  <th className="whitespace-nowrap px-3 py-2.5 font-medium">PII</th>
                )}
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {pageData.items.map((item, idx) => {
                const rowId = String(item.id ?? idx);
                const displayRow = revealedRows[rowId] ?? item;
                const isRevealed = Boolean(revealedRows[rowId]);
                return (
                  <tr key={rowId} className="transition hover:bg-ivory">
                    {columns.map((col) => (
                      <td
                        key={col}
                        className="max-w-xs truncate whitespace-nowrap px-3 py-2 font-mono text-ink"
                      >
                        {formatCellValue(displayRow[col])}
                      </td>
                    ))}
                    {PII_COLLECTIONS.has(activeTab) && (
                      <td className="whitespace-nowrap px-3 py-2">
                        {isRevealed ? (
                          <Badge tone="success">Revealed</Badge>
                        ) : (
                          <button
                            type="button"
                            onClick={() => void handleReveal(rowId)}
                            className="inline-flex items-center gap-1 rounded-lg border border-line bg-white px-2 py-0.5 text-[11px] font-medium text-ink hover:border-gold-500"
                          >
                            <Eye className="h-3 w-3" />
                            <span>Reveal</span>
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </Table>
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
              disabled={skip === 0 || loadingTable}
              className="border-line text-ink"
            >
              Previous
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setSkip(skip + PAGE_SIZE)}
              disabled={skip + PAGE_SIZE >= total || loadingTable}
              className="border-line text-ink"
            >
              Next
            </Button>
          </div>
        </div>
      </Card>

      <Modal
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        title="Reset sandbox data?"
        subtitle="This wipes and recreates all synthetic hotel collections, tasks, and audit events for this hotel. User accounts and saved eval runs are preserved."
      >
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setConfirmOpen(false)} disabled={resetting}>
            Cancel
          </Button>
          <Button onClick={() => void handleConfirmReset()} disabled={resetting}>
            {resetting ? "Resetting..." : "Confirm reset"}
          </Button>
        </div>
      </Modal>
    </div>
  );
}
