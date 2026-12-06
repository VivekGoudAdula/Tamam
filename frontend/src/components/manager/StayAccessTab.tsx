import { Check, Copy, KeyRound, Printer, QrCode, RefreshCw } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { apiRequest } from "../../lib/api";
import { Badge, Button, Card, EmptyState, Input, Select, Skeleton, Toast } from "../ui";

interface StayAccessItem {
  id: string;
  booking_code: string;
  guest_name: string;
  room_number: string;
  status: string;
  check_in: string;
  check_out: string;
  expires_at: string;
  stay_token: string;
  is_demo: boolean;
}

/**
 * Manager Stay Access page displaying booking codes, signed QR codes, and /s/<token> links.
 */
export function StayAccessTab() {
  const [items, setItems] = useState<StayAccessItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [selectedPrintId, setSelectedPrintId] = useState<string | null>(null);

  const loadStayAccess = useCallback(async () => {
    setError(null);
    try {
      const data = await apiRequest<StayAccessItem[]>("/manager/stay-access");
      setItems(data);
    } catch {
      setError("Failed to load stay access passes.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadStayAccess();
  }, [loadStayAccess]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items.filter((item) => {
      if (statusFilter !== "all" && item.status !== statusFilter) {
        return false;
      }
      if (!q) {
        return true;
      }
      return (
        item.room_number.toLowerCase().includes(q) ||
        item.guest_name.toLowerCase().includes(q) ||
        item.booking_code.toLowerCase().includes(q)
      );
    });
  }, [items, search, statusFilter]);

  async function copyText(key: string, value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedId(key);
      window.setTimeout(() => setCopiedId((prev) => (prev === key ? null : prev)), 2000);
    } catch {
      setError("Clipboard copy failed. Please copy manually.");
    }
  }

  function handlePrintCard(id: string | null) {
    setSelectedPrintId(id);
    window.setTimeout(() => {
      window.print();
    }, 50);
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 print:hidden">
        <div>
          <h2 className="font-display text-3xl font-semibold text-navy-950">Stay Access</h2>
          <p className="mt-1 text-sm text-muted">
            Booking codes, signed room QR codes, and direct stay links (valid from booking through
            check-out + 2h).
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void loadStayAccess()}
            className="border-line text-ink"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Refresh</span>
          </Button>
          <Button size="sm" onClick={() => handlePrintCard(null)}>
            <Printer className="h-3.5 w-3.5" />
            <span>Print all</span>
          </Button>
        </div>
      </div>

      {error && (
        <div className="print:hidden">
          <Toast tone="danger" message={error} />
        </div>
      )}

      <Card className="print:hidden">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Input
            label="Search"
            placeholder="Room, guest name, or booking code..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <Select
            label="Stay status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="all">All active &amp; upcoming stays</option>
            <option value="in_house">In-house</option>
            <option value="arriving">Arriving today</option>
            <option value="upcoming">Pre-arrival (upcoming)</option>
            <option value="departing">Departing today</option>
          </Select>
          <div className="flex items-end text-xs text-muted">
            Showing <span className="mx-1 font-mono font-semibold text-ink">{filtered.length}</span>{" "}
            of {items.length} reservations
          </div>
        </div>
      </Card>

      {loading ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, idx) => (
            <Skeleton key={idx} className="h-56 w-full" />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          title="No matching stays"
          description="Try clearing the search or status filter."
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((item) => {
            const stayUrl = `${window.location.origin}/s/${item.stay_token}`;
            const hiddenInPrint = selectedPrintId !== null && selectedPrintId !== item.id;
            return (
              <Card
                key={item.id}
                className={`flex flex-col justify-between gap-4 print:break-inside-avoid print:border-slate-300 print:bg-white print:text-black ${
                  hiddenInPrint ? "print:hidden" : ""
                }`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-display text-xl font-semibold text-navy-950 print:text-black">
                        Room {item.room_number}
                      </span>
                      {item.is_demo && <Badge tone="gold">Demo stay</Badge>}
                    </div>
                    <p className="mt-0.5 truncate text-sm font-medium text-ink print:text-black">
                      {item.guest_name}
                    </p>
                    <p className="mt-1 text-[11px] text-muted print:text-slate-600">
                      {new Date(item.check_in).toLocaleDateString()} →{" "}
                      {new Date(item.check_out).toLocaleDateString()}
                    </p>
                  </div>
                  <Badge
                    tone={
                      item.status === "in_house"
                        ? "success"
                        : item.status === "departing"
                          ? "warning"
                          : "navy"
                    }
                  >
                    {item.status.replace("_", " ")}
                  </Badge>
                </div>

                <div className="flex items-center gap-4 rounded-xl border border-line bg-sand/60 p-3 print:border-slate-300 print:bg-white">
                  <div className="shrink-0 rounded-lg bg-white p-1.5 shadow-sm">
                    <QRCodeSVG value={stayUrl} size={92} level="M" />
                  </div>
                  <div className="min-w-0 flex-1 space-y-2 text-xs">
                    <div>
                      <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-muted print:text-slate-600">
                        <KeyRound className="h-3 w-3" />
                        <span>Booking code</span>
                      </div>
                      <div className="mt-0.5 font-mono text-base font-bold tracking-wider text-gold-300 print:text-black">
                        {item.booking_code}
                      </div>
                    </div>

                    <div>
                      <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-muted print:text-slate-600">
                        <QrCode className="h-3 w-3" />
                        <span>QR link</span>
                      </div>
                      <div className="mt-0.5 truncate font-mono text-[11px] text-ink print:text-slate-800">
                        /s/{item.stay_token}
                      </div>
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap gap-2 print:hidden">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void copyText(`code-${item.id}`, item.booking_code)}
                    className="flex-1 border-line text-ink"
                  >
                    {copiedId === `code-${item.id}` ? (
                      <Check className="h-3.5 w-3.5 text-success" />
                    ) : (
                      <Copy className="h-3.5 w-3.5" />
                    )}
                    <span>{copiedId === `code-${item.id}` ? "Copied code" : "Copy code"}</span>
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void copyText(`link-${item.id}`, stayUrl)}
                    className="flex-1 border-line text-ink"
                  >
                    {copiedId === `link-${item.id}` ? (
                      <Check className="h-3.5 w-3.5 text-success" />
                    ) : (
                      <Copy className="h-3.5 w-3.5" />
                    )}
                    <span>{copiedId === `link-${item.id}` ? "Copied link" : "Copy link"}</span>
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`Print Room ${item.room_number} pass`}
                    onClick={() => handlePrintCard(item.id)}
                  >
                    <Printer className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
