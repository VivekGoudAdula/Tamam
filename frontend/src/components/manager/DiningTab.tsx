import { Calendar, Plus, Printer, RefreshCw, UtensilsCrossed } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Input, Modal, Select } from "../ui";
import { apiRequest } from "../../lib/api";

interface TableBookingRow {
  id: string;
  code: string;
  restaurant_id: string;
  restaurant_name: string;
  date: string;
  time: string;
  party_size: number;
  guest_name: string;
  guest_email: string;
  guest_phone: string;
  notes: string;
  status: string;
  source: string;
  room_number?: string | null;
  decline_reason?: string | null;
  cancel_reason?: string | null;
}

interface SlotTimeline {
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  slots: {
    id: string;
    time: string;
    seats_total: number;
    seats_booked: number;
    seats_left: number;
    blocked: boolean;
  }[];
}

const STATUS_BADGE: Record<string, "success" | "warning" | "danger" | "neutral" | "gold"> = {
  confirmed: "success",
  requested: "warning",
  seated: "gold",
  completed: "neutral",
  declined: "danger",
  cancelled: "danger",
  no_show: "danger",
};

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

function tomorrowIso(): string {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  return d.toISOString().slice(0, 10);
}

/**
 * Manager portal Restaurants > Reservations tab: slot timelines, status actions, move, walk-in, and print.
 */
export function DiningTab() {
  const [dateStr, setDateStr] = useState(todayIso);
  const [restaurantFilter, setRestaurantFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [bookings, setBookings] = useState<TableBookingRow[]>([]);
  const [timelines, setTimelines] = useState<SlotTimeline[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  // Action modal state
  const [reasonModal, setReasonModal] = useState<{
    id: string;
    code: string;
    action: "decline" | "cancel";
  } | null>(null);
  const [reasonText, setReasonText] = useState("");
  const [moveModal, setMoveModal] = useState<TableBookingRow | null>(null);
  const [moveDate, setMoveDate] = useState("");
  const [moveTime, setMoveTime] = useState("");

  // Walk-in modal state
  const [walkInOpen, setWalkInOpen] = useState(false);
  const [walkInRestId, setWalkInRestId] = useState("");
  const [walkInTime, setWalkInTime] = useState("19:00");
  const [walkInParty, setWalkInParty] = useState("2");
  const [walkInName, setWalkInName] = useState("");
  const [walkInPhone, setWalkInPhone] = useState("");
  const [walkInNotes, setWalkInNotes] = useState("");

  const loadData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const qs = new URLSearchParams({ date: dateStr });
      if (restaurantFilter) qs.set("restaurant_id", restaurantFilter);
      if (statusFilter) qs.set("status", statusFilter);
      const res = await apiRequest<{
        date: string;
        bookings: TableBookingRow[];
        timelines: SlotTimeline[];
      }>(`/manager/table-bookings?${qs.toString()}`);
      setBookings(res.bookings);
      setTimelines(res.timelines);
      if (!walkInRestId && res.timelines.length > 0) {
        setWalkInRestId(res.timelines[0].restaurant_id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load dining reservations.");
    } finally {
      setLoading(false);
    }
  }, [dateStr, restaurantFilter, statusFilter, walkInRestId]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function runAction(id: string, action: string, reason = "") {
    setError("");
    try {
      await apiRequest(`/manager/table-bookings/${id}/${action}`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      });
      setReasonModal(null);
      setReasonText("");
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed.");
    }
  }

  async function submitMove() {
    if (!moveModal) return;
    setError("");
    try {
      await apiRequest(`/manager/table-bookings/${moveModal.id}/move`, {
        method: "POST",
        body: JSON.stringify({ date: moveDate, time: moveTime }),
      });
      setMoveModal(null);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not move booking.");
    }
  }

  async function submitWalkIn(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      await apiRequest("/manager/table-bookings/walk-in", {
        method: "POST",
        body: JSON.stringify({
          restaurant_id: walkInRestId,
          date: dateStr,
          time: walkInTime,
          party_size: Number(walkInParty) || 2,
          guest_name: walkInName,
          guest_phone: walkInPhone,
          notes: walkInNotes,
          source: "walk_in",
        }),
      });
      setWalkInOpen(false);
      setWalkInName("");
      setWalkInPhone("");
      setWalkInNotes("");
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add walk-in booking.");
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 print:hidden">
        <div>
          <h2 className="font-serif text-2xl font-semibold text-ink">Restaurants · Reservations</h2>
          <p className="text-sm text-muted">
            Manage table requests, slot capacities, walk-ins, and guest seating.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" onClick={() => setDateStr(todayIso())}>
            Today
          </Button>
          <Button size="sm" variant="secondary" onClick={() => setDateStr(tomorrowIso())}>
            Tomorrow
          </Button>
          <Input
            type="date"
            value={dateStr}
            onChange={(e) => setDateStr(e.target.value)}
            className="w-40"
          />
          <Button size="sm" variant="secondary" onClick={() => window.print()}>
            <Printer className="mr-1.5 h-4 w-4" /> Print list
          </Button>
          <Button size="sm" onClick={() => setWalkInOpen(true)}>
            <Plus className="mr-1.5 h-4 w-4" /> Add walk-in / phone
          </Button>
          <Button size="sm" variant="secondary" onClick={() => void loadData()}>
            <RefreshCw className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-danger/40 bg-danger/10 px-4 py-2.5 text-sm text-red-200">
          {error}
        </div>
      )}

      {/* Per-restaurant slot capacity timeline */}
      <div className="grid gap-4 lg:grid-cols-2 print:hidden">
        {timelines.map((tl) => (
          <Card key={tl.restaurant_id} className="p-4">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <UtensilsCrossed className="h-4 w-4 text-gold" />
                <h3 className="font-serif text-base font-semibold text-ink">{tl.restaurant_name}</h3>
                <span className="text-xs text-muted">{tl.cuisine}</span>
              </div>
              <span className="text-xs text-muted">
                {tl.slots.reduce((acc, s) => acc + s.seats_booked, 0)} /{" "}
                {tl.slots.reduce((acc, s) => acc + s.seats_total, 0)} covers
              </span>
            </div>
            {tl.slots.length === 0 ? (
              <p className="text-xs text-muted">No slots generated for {dateStr}.</p>
            ) : (
              <div className="flex flex-wrap gap-2">
                {tl.slots.map((s) => (
                  <div
                    key={s.id}
                    className={`rounded-lg border px-2.5 py-1.5 text-xs ${
                      s.blocked
                        ? "border-danger/30 bg-danger/10 text-red-200"
                        : s.seats_left === 0
                        ? "border-amber-500/40 bg-amber-500/10 text-amber-200"
                        : "border-line bg-white/5 text-ink"
                    }`}
                  >
                    <span className="font-semibold">{s.time}</span>{" "}
                    <span className="text-muted">
                      {s.seats_booked}/{s.seats_total}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </Card>
        ))}
      </div>

      {/* Filters */}
      <div className="flex flex-wrap gap-3 print:hidden">
        <Select
          value={restaurantFilter}
          onChange={(e) => setRestaurantFilter(e.target.value)}
          className="w-52"
        >
          <option value="">All restaurants</option>
          {timelines.map((tl) => (
            <option key={tl.restaurant_id} value={tl.restaurant_id}>
              {tl.restaurant_name}
            </option>
          ))}
        </Select>
        <Select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="w-44"
        >
          <option value="">All statuses</option>
          <option value="requested">Requested</option>
          <option value="confirmed">Confirmed</option>
          <option value="seated">Seated</option>
          <option value="completed">Completed</option>
          <option value="declined">Declined</option>
          <option value="cancelled">Cancelled</option>
          <option value="no_show">No-show</option>
        </Select>
      </div>

      {/* Bookings table */}
      <Card className="overflow-x-auto p-4">
        <div className="mb-3 hidden items-center gap-2 print:flex">
          <Calendar className="h-4 w-4" />
          <span className="font-serif text-lg font-semibold">Dining Reservations · {dateStr}</span>
        </div>
        {loading ? (
          <p className="py-6 text-center text-sm text-muted">Loading reservations...</p>
        ) : bookings.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted">No table reservations for {dateStr}.</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line text-xs uppercase text-muted">
              <tr>
                <th className="py-2 pr-3">Time</th>
                <th className="py-2 pr-3">Code</th>
                <th className="py-2 pr-3">Restaurant</th>
                <th className="py-2 pr-3">Guest</th>
                <th className="py-2 pr-3">Party</th>
                <th className="py-2 pr-3">Notes / Allergies</th>
                <th className="py-2 pr-3">Status</th>
                <th className="py-2 text-right print:hidden">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/60">
              {bookings.map((b) => (
                <tr key={b.id}>
                  <td className="py-2.5 pr-3 font-medium text-ink">{b.time}</td>
                  <td className="py-2.5 pr-3 font-mono text-xs text-gold">{b.code}</td>
                  <td className="py-2.5 pr-3 text-ink">{b.restaurant_name}</td>
                  <td className="py-2.5 pr-3">
                    <div className="text-ink">{b.guest_name}</div>
                    <div className="text-xs text-muted">
                      {b.room_number ? `Room ${b.room_number}` : b.guest_phone || b.guest_email || b.source}
                    </div>
                  </td>
                  <td className="py-2.5 pr-3 text-ink">{b.party_size}</td>
                  <td className="py-2.5 pr-3 text-xs text-muted">{b.notes || "—"}</td>
                  <td className="py-2.5 pr-3">
                    <Badge tone={STATUS_BADGE[b.status] || "neutral"}>{b.status}</Badge>
                  </td>
                  <td className="py-2.5 text-right print:hidden">
                    <div className="flex flex-wrap justify-end gap-1.5">
                      {b.status === "requested" && (
                        <>
                          <Button size="sm" onClick={() => void runAction(b.id, "confirm")}>
                            Confirm
                          </Button>
                          <Button
                            size="sm"
                            variant="secondary"
                            className="border-danger/40 text-danger hover:bg-danger/10"
                            onClick={() => {
                              setReasonText("");
                              setReasonModal({ id: b.id, code: b.code, action: "decline" });
                            }}
                          >
                            Decline
                          </Button>
                        </>
                      )}
                      {b.status === "confirmed" && (
                        <Button size="sm" onClick={() => void runAction(b.id, "seat")}>
                          Seat
                        </Button>
                      )}
                      {(b.status === "confirmed" || b.status === "seated") && (
                        <>
                          <Button size="sm" variant="secondary" onClick={() => void runAction(b.id, "complete")}>
                            Complete
                          </Button>
                          <Button size="sm" variant="secondary" onClick={() => void runAction(b.id, "no_show")}>
                            No-show
                          </Button>
                        </>
                      )}
                      {["requested", "confirmed", "seated"].includes(b.status) && (
                        <>
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => {
                              setMoveModal(b);
                              setMoveDate(b.date);
                              setMoveTime(b.time);
                            }}
                          >
                            Move
                          </Button>
                          <Button
                            size="sm"
                            variant="secondary"
                            className="border-danger/40 text-danger hover:bg-danger/10"
                            onClick={() => {
                              setReasonText("");
                              setReasonModal({ id: b.id, code: b.code, action: "cancel" });
                            }}
                          >
                            Cancel
                          </Button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      {/* Decline / Cancel reason modal */}
      <Modal
        open={Boolean(reasonModal)}
        onClose={() => setReasonModal(null)}
        title={reasonModal ? `${reasonModal.action === "decline" ? "Decline" : "Cancel"} ${reasonModal.code}` : ""}
      >
        {reasonModal && (
          <div className="space-y-4">
            <Input
              label="Reason"
              tone="dark"
              value={reasonText}
              onChange={(e) => setReasonText(e.target.value)}
              placeholder="Enter reason (required for decline)..."
            />
            <div className="flex justify-end gap-2">
              <Button variant="secondary" size="sm" onClick={() => setReasonModal(null)}>
                Close
              </Button>
              <Button
                variant="secondary"
                className="border-danger/40 text-red-200 hover:bg-danger/20"
                size="sm"
                onClick={() => void runAction(reasonModal.id, reasonModal.action, reasonText)}
              >
                Confirm {reasonModal.action}
              </Button>
            </div>
          </div>
        )}
      </Modal>

      {/* Move slot modal */}
      <Modal
        open={Boolean(moveModal)}
        onClose={() => setMoveModal(null)}
        title={moveModal ? `Move ${moveModal.code}` : ""}
      >
        {moveModal && (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <Input label="Date" tone="dark" type="date" value={moveDate} onChange={(e) => setMoveDate(e.target.value)} />
              <Input label="Time" tone="dark" type="time" value={moveTime} onChange={(e) => setMoveTime(e.target.value)} />
            </div>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" size="sm" onClick={() => setMoveModal(null)}>
                Cancel
              </Button>
              <Button size="sm" onClick={() => void submitMove()}>
                Move booking
              </Button>
            </div>
          </div>
        )}
      </Modal>

      {/* Walk-in / phone modal */}
      <Modal
        open={walkInOpen}
        onClose={() => setWalkInOpen(false)}
        title="Add walk-in / phone reservation"
      >
        <form onSubmit={(e) => void submitWalkIn(e)} className="space-y-3">
          <Select label="Restaurant" tone="dark" value={walkInRestId} onChange={(e) => setWalkInRestId(e.target.value)}>
            {timelines.map((tl) => (
              <option key={tl.restaurant_id} value={tl.restaurant_id}>
                {tl.restaurant_name}
              </option>
            ))}
          </Select>
          <div className="grid grid-cols-2 gap-3">
            <Input label="Time" tone="dark" type="time" value={walkInTime} onChange={(e) => setWalkInTime(e.target.value)} required />
            <Input
              label="Party size"
              tone="dark"
              type="number"
              min={1}
              max={50}
              value={walkInParty}
              onChange={(e) => setWalkInParty(e.target.value)}
              placeholder="Party size"
              required
            />
          </div>
          <Input
            label="Guest name"
            tone="dark"
            value={walkInName}
            onChange={(e) => setWalkInName(e.target.value)}
            placeholder="Guest name"
            required
          />
          <Input
            label="Phone (optional)"
            tone="dark"
            value={walkInPhone}
            onChange={(e) => setWalkInPhone(e.target.value)}
            placeholder="Phone (optional)"
          />
          <Input
            label="Notes (optional)"
            tone="dark"
            value={walkInNotes}
            onChange={(e) => setWalkInNotes(e.target.value)}
            placeholder="Allergies / occasion / notes"
          />
          <div className="flex justify-end gap-2 pt-1">
            <Button type="button" variant="secondary" size="sm" onClick={() => setWalkInOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" size="sm">
              Save booking
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
