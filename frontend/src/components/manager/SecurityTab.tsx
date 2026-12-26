import { useAuth } from "../../context/AuthContext";
import { RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, EmptyState, Skeleton, Table } from "../ui";
import { apiRequest } from "../../lib/api";

interface SecurityEventItem {
  id: string;
  guest_id: string;
  guest_name: string;
  room: string;
  message: string;
  rule: string;
  created_at: string;
}

interface SecurityEventsResponse {
  total: number;
  skip: number;
  limit: number;
  items: SecurityEventItem[];
}

const PAGE_SIZE = 20;

/**
 * Manager Security tab listing flagged prompt-injection and policy security events.
 */
export function SecurityTab() {
  const zone = useAuth().user?.hotel_timezone || "UTC";
  const [data, setData] = useState<SecurityEventsResponse | null>(null);
  const [skip, setSkip] = useState(0);
  const [loading, setLoading] = useState(false);

  const loadEvents = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiRequest<SecurityEventsResponse>(
        `/manager/security?skip=${skip}&limit=${PAGE_SIZE}`,
      );
      setData(res);
    } finally {
      setLoading(false);
    }
  }, [skip]);

  useEffect(() => {
    void loadEvents();
  }, [loadEvents]);

  const total = data?.total ?? 0;
  const startRow = total === 0 ? 0 : skip + 1;
  const endRow = Math.min(skip + PAGE_SIZE, total);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-3xl font-semibold text-navy-950">Security Events</h2>
          <p className="mt-1 text-sm text-muted">
            Blocked prompt-injection and unauthorized data-access attempts.
          </p>
        </div>

        <Button
          size="sm"
          variant="secondary"
          onClick={() => void loadEvents()}
          disabled={loading}
          className="border-line text-ink"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          <span>Refresh</span>
        </Button>
      </div>

      <Card>
        {loading ? (
          <div className="space-y-2">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : !data || data.items.length === 0 ? (
          <EmptyState title="No security events recorded" />
        ) : (
          <Table>
            <thead className="sticky top-0 bg-sand text-muted">
              <tr>
                <th className="px-3 py-2.5 font-medium">Time ({zone})</th>
                <th className="px-3 py-2.5 font-medium">Guest</th>
                <th className="px-3 py-2.5 font-medium">Room</th>
                <th className="px-3 py-2.5 font-medium">Rule</th>
                <th className="px-3 py-2.5 font-medium">Message (redacted)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.items.map((ev) => (
                <tr key={ev.id} className="transition hover:bg-ivory">
                  <td className="whitespace-nowrap px-3 py-2 font-mono tabular-nums text-muted">
                    {new Date(ev.created_at).toLocaleString("en-GB", { timeZone: zone })}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 font-medium text-ink">
                    {ev.guest_name}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-ink">{ev.room}</td>
                  <td className="whitespace-nowrap px-3 py-2">
                    <Badge tone="danger" className="font-mono">
                      {ev.rule}
                    </Badge>
                  </td>
                  <td className="max-w-md truncate px-3 py-2 text-muted">{ev.message}</td>
                </tr>
              ))}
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
