import { useCallback, useEffect, useState } from "react";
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
    <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold text-white">Security events</h2>
        <button
          type="button"
          onClick={() => void loadEvents()}
          disabled={loading}
          className="rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
        >
          Refresh
        </button>
      </div>

      <div className="mt-4 overflow-x-auto">
        {loading ? (
          <p className="py-8 text-center text-sm text-slate-400">Loading security events...</p>
        ) : !data || data.items.length === 0 ? (
          <p className="py-8 text-center text-sm text-slate-400">No security events recorded.</p>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-slate-400">
                <th className="px-3 py-2 font-medium">Time</th>
                <th className="px-3 py-2 font-medium">Guest</th>
                <th className="px-3 py-2 font-medium">Room</th>
                <th className="px-3 py-2 font-medium">Rule</th>
                <th className="px-3 py-2 font-medium">Message (redacted)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {data.items.map((ev) => (
                <tr key={ev.id} className="hover:bg-slate-950/40">
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-slate-300">
                    {new Date(ev.created_at).toLocaleString()}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-slate-200">{ev.guest_name}</td>
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-slate-300">
                    {ev.room}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-rose-300">{ev.rule}</td>
                  <td className="max-w-md truncate px-3 py-2 text-slate-300">{ev.message}</td>
                </tr>
              ))}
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
