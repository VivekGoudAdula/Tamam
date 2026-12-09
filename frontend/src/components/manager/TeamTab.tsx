import {
  Calendar,
  Check,
  Copy,
  KeyRound,
  Plus,
  RefreshCw,
  Search,
  Send,
  UserCheck,
  UserPlus,
  UserX,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { apiRequest, ApiError } from "../../lib/api";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Input,
  Modal,
  Select,
  Skeleton,
  Table,
  Toast,
} from "../ui";

type Department = "front_desk" | "housekeeping" | "engineering" | "fnb" | "security";
type AvailabilityStatus = "off_shift" | "available" | "busy" | "on_break";

interface TeamMember {
  id: string;
  user_id: string | null;
  name: string;
  email: string;
  phone: string | null;
  department: Department;
  languages: string[];
  role: "staff" | "supervisor";
  active: boolean;
  shift_toggle: string | null;
  on_shift_scheduled: boolean;
  active_tasks: number;
  capacity: number;
  availability: AvailabilityStatus;
  weekly_shifts: Record<string, string[]>;
  status?: "invited" | "active" | "deactivated" | "invite_expired";
  invite_sent_at?: string | null;
  email_status?: string | null;
  email_error?: string | null;
  one_off_shifts: { date: string; shift: string }[];
  must_change_password: boolean;
  has_pending_invite: boolean;
}

interface TeamResponse {
  staff: TeamMember[];
  department_capacities: Record<Department, number>;
}

const DEPARTMENTS: Department[] = ["front_desk", "housekeeping", "engineering", "fnb", "security"];
const LANGUAGES = ["en", "ar", "hi", "ur", "tl", "ml"];
const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
const SHIFTS = ["morning", "evening", "night"] as const;

const AVAIL_BADGE: Record<
  AvailabilityStatus,
  { label: string; tone: "success" | "danger" | "warning" | "neutral" }
> = {
  available: { label: "available", tone: "success" },
  busy: { label: "busy", tone: "danger" },
  on_break: { label: "on_break", tone: "warning" },
  off_shift: { label: "off_shift", tone: "neutral" },
};

/**
 * Manager Team page: live staff availability, capacities, create/deactivate, password reset, and shifts.
 */
export function TeamTab() {
  const [data, setData] = useState<TeamResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newPhone, setNewPhone] = useState("");
  const [newDept, setNewDept] = useState<Department>("housekeeping");
  const [newRole, setNewRole] = useState<"staff" | "supervisor">("staff");
  const [newLangs, setNewLangs] = useState<string[]>(["en"]);
  const [creating, setCreating] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [highlightedStaffId, setHighlightedStaffId] = useState<string | null>(null);
  const [credentialBanner, setCredentialBanner] = useState<{
    title: string;
    value: string;
  } | null>(null);
  const [copied, setCopied] = useState(false);

  const [shiftMember, setShiftMember] = useState<TeamMember | null>(null);
  const [weeklyDraft, setWeeklyDraft] = useState<Record<string, string[]>>({});
  const [oneOffDate, setOneOffDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [oneOffShift, setOneOffShift] = useState<"morning" | "evening" | "night">("morning");
  const [savingShifts, setSavingShifts] = useState(false);

  const [capDraft, setCapDraft] = useState<Record<Department, number>>({
    front_desk: 2,
    housekeeping: 2,
    engineering: 2,
    fnb: 2,
    security: 2,
  });
  const [savingCaps, setSavingCaps] = useState(false);

  const loadTeam = useCallback(async () => {
    try {
      const res = await apiRequest<TeamResponse>("/manager/team");
      setData(res);
      setCapDraft(res.department_capacities);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load team");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadTeam();
    const timer = window.setInterval(() => void loadTeam(), 5000);
    return () => window.clearInterval(timer);
  }, [loadTeam]);

  function toggleLang(lang: string) {
    setNewLangs((prev) =>
      prev.includes(lang)
        ? prev.length > 1
          ? prev.filter((l) => l !== lang)
          : prev
        : [...prev, lang],
    );
  }

  async function handleCreateStaff(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setCreating(true);
    setError(null);
    try {
      const res = await apiRequest<{
        id: string;
        name: string;
        masked_email: string;
        invite_url: string;
        email_status: string;
      }>("/manager/team", {
        method: "POST",
        body: JSON.stringify({
          name: newName.trim(),
          email: newEmail.trim(),
          phone: newPhone.trim() || null,
          department: newDept,
          languages: newLangs,
          role: newRole,
        }),
      });
      setCreateOpen(false);
      setNewName("");
      setNewEmail("");
      setNewPhone("");
      setHighlightedStaffId(res.id);
      if (res.email_status === "failed" || res.email_status === "not_configured") {
        setError(`Email failed to send to ${res.masked_email}. Check SMTP settings.`);
      } else {
        setToast(`Invite sent to ${res.masked_email}.`);
      }
      await loadTeam();
      window.setTimeout(() => {
        document.getElementById(`staff-row-${res.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 150);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create team member");
    } finally {
      setCreating(false);
    }
  }

  async function handleSaveCapacities() {
    setSavingCaps(true);
    setError(null);
    try {
      await apiRequest("/manager/team/capacities", {
        method: "PATCH",
        body: JSON.stringify({ capacities: capDraft }),
      });
      setToast("Department capacities updated.");
      await loadTeam();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save capacities");
    } finally {
      setSavingCaps(false);
    }
  }

  async function handleToggleActive(member: TeamMember) {
    setError(null);
    try {
      if (member.active) {
        const res = await apiRequest<{ reassigned_tasks: number }>(
          `/manager/team/${member.id}/deactivate`,
          { method: "POST" },
        );
        setToast(
          `Deactivated ${member.name}. Reassigned ${res.reassigned_tasks} open task(s).`,
        );
      } else {
        await apiRequest(`/manager/team/${member.id}/reactivate`, { method: "POST" });
        setToast(`Reactivated ${member.name}.`);
      }
      await loadTeam();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update status");
    }
  }

  async function handleResetPassword(member: TeamMember) {
    setError(null);
    try {
      const res = await apiRequest<{
        email_status: string;
        masked_email: string;
      }>(
        `/manager/team/${member.id}/reset-password`,
        { method: "POST" },
      );
      if (res.email_status === "failed" || res.email_status === "not_configured") {
        setError(`Password reset email failed for ${res.masked_email}. Check SMTP settings.`);
      } else {
        setToast(`Password reset email sent to ${res.masked_email}.`);
      }
      await loadTeam();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to reset password");
    }
  }

  async function handleResendInvite(member: TeamMember) {
    setError(null);
    try {
      const res = await apiRequest<{
        email_status: string;
        masked_email: string;
      }>(`/manager/team/${member.id}/resend-invite`, { method: "POST" });
      if (res.email_status === "failed" || res.email_status === "not_configured") {
        setError(`Invite email failed for ${res.masked_email}. Check SMTP settings.`);
      } else {
        setToast(`Invite resent to ${res.masked_email}.`);
      }
      await loadTeam();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to resend invite");
    }
  }

  function openShiftEditor(member: TeamMember) {
    setShiftMember(member);
    setWeeklyDraft(JSON.parse(JSON.stringify(member.weekly_shifts || {})) as Record<string, string[]>);
  }

  function toggleWeeklyShift(day: string, shift: string) {
    setWeeklyDraft((prev) => {
      const current = prev[day] || [];
      const next = current.includes(shift)
        ? current.filter((s) => s !== shift)
        : [...current, shift];
      return { ...prev, [day]: next };
    });
  }

  async function handleSaveWeeklyShifts() {
    if (!shiftMember) return;
    setSavingShifts(true);
    try {
      await apiRequest(`/manager/team/${shiftMember.id}`, {
        method: "PATCH",
        body: JSON.stringify({ weekly_shifts: weeklyDraft }),
      });
      setToast(`Saved weekly shifts for ${shiftMember.name}.`);
      setShiftMember(null);
      await loadTeam();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save shifts");
    } finally {
      setSavingShifts(false);
    }
  }

  async function handleAddOneOffShift() {
    if (!shiftMember) return;
    setSavingShifts(true);
    try {
      await apiRequest(`/manager/team/${shiftMember.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          add_one_off_shift: { date: oneOffDate, shift: oneOffShift },
        }),
      });
      setToast(`Added one-off ${oneOffShift} shift on ${oneOffDate}.`);
      await loadTeam();
      setShiftMember((prev) =>
        prev
          ? {
              ...prev,
              one_off_shifts: [
                ...prev.one_off_shifts.filter(
                  (s) => !(s.date === oneOffDate && s.shift === oneOffShift),
                ),
                { date: oneOffDate, shift: oneOffShift },
              ],
            }
          : null,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add shift");
    } finally {
      setSavingShifts(false);
    }
  }

  async function handleRemoveOneOffShift(date: string, shift: string) {
    if (!shiftMember) return;
    setSavingShifts(true);
    try {
      await apiRequest(`/manager/team/${shiftMember.id}`, {
        method: "PATCH",
        body: JSON.stringify({ remove_one_off_shift: { date, shift } }),
      });
      await loadTeam();
      setShiftMember((prev) =>
        prev
          ? {
              ...prev,
              one_off_shifts: prev.one_off_shifts.filter(
                (s) => !(s.date === date && s.shift === shift),
              ),
            }
          : null,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to remove shift");
    } finally {
      setSavingShifts(false);
    }
  }

  async function copyCredential(val: string) {
    await navigator.clipboard.writeText(val);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-3xl font-semibold text-navy-950">Team &amp; Availability</h2>
          <p className="mt-1 text-sm text-muted">
            Manage staff accounts, live availability, department capacities, and shift schedules.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void loadTeam()}
            className="border-line text-ink"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Refresh</span>
          </Button>
          <Button size="sm" onClick={() => setCreateOpen(true)}>
            <UserPlus className="h-3.5 w-3.5" />
            <span>Add staff</span>
          </Button>
        </div>
      </div>

      {error && <Toast tone="danger" message={error} />}
      {toast && <Toast tone="success" message={toast} />}

      {credentialBanner && (
        <Card className="border-gold-500/50 bg-sand/70">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-xs font-semibold text-gold-300">{credentialBanner.title}</div>
              <div className="mt-1 font-mono text-sm font-bold text-ink">
                {credentialBanner.value}
              </div>
            </div>
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="secondary"
                onClick={() => void copyCredential(credentialBanner.value)}
                className="border-line text-ink"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-success" /> : <Copy className="h-3.5 w-3.5" />}
                <span>{copied ? "Copied" : "Copy"}</span>
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setCredentialBanner(null)}>
                Dismiss
              </Button>
            </div>
          </div>
        </Card>
      )}

      {/* Department Capacities */}
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-navy-950">Department active-task capacity</h3>
            <p className="text-xs text-muted">
              Staff at or above capacity are automatically marked busy.
            </p>
          </div>
          <Button size="sm" disabled={savingCaps} onClick={() => void handleSaveCapacities()}>
            {savingCaps ? "Saving..." : "Save capacities"}
          </Button>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
          {DEPARTMENTS.map((dept) => (
            <Input
              key={dept}
              label={dept.replace("_", " ")}
              type="number"
              min={1}
              max={20}
              value={String(capDraft[dept] ?? 2)}
              onChange={(e) =>
                setCapDraft((prev) => ({
                  ...prev,
                  [dept]: Math.max(1, Number(e.target.value) || 1),
                }))
              }
            />
          ))}
        </div>
      </Card>

      {/* Team Table */}
      <Card>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="relative w-full max-w-xs">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search name, email, department..."
              className="w-full rounded-xl border border-line bg-paper py-2 pl-9 pr-3 text-xs text-ink placeholder:text-muted focus:border-gold-500 focus:outline-none"
            />
          </div>
          <span className="text-[11px] text-muted">Sorted newest first</span>
        </div>
        {loading ? (
          <div className="space-y-2">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
        ) : !data || data.staff.length === 0 ? (
          <EmptyState title="No staff members" />
        ) : (
          <Table>
            <thead className="sticky top-0 bg-sand text-muted">
              <tr>
                <th className="px-3 py-2.5 font-medium">Staff</th>
                <th className="px-3 py-2.5 font-medium">Department</th>
                <th className="px-3 py-2.5 font-medium">Languages</th>
                <th className="px-3 py-2.5 font-medium">Availability</th>
                <th className="px-3 py-2.5 font-medium">Load</th>
                <th className="px-3 py-2.5 font-medium">Status</th>
                <th className="px-3 py-2.5 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.staff
                .filter((m) => {
                  const q = searchQuery.trim().toLowerCase();
                  if (!q) return true;
                  return (
                    m.name.toLowerCase().includes(q) ||
                    m.email.toLowerCase().includes(q) ||
                    m.department.toLowerCase().includes(q)
                  );
                })
                .map((m) => {
                  const rowStatus = m.status ?? (m.active ? "active" : "deactivated");
                  return (
                <tr
                  key={m.id}
                  id={`staff-row-${m.id}`}
                  className={`transition hover:bg-ivory/60 ${
                    highlightedStaffId === m.id ? "bg-gold-500/15" : ""
                  }`}
                >
                  <td className="px-3 py-2.5">
                    <div className="font-semibold text-navy-950">{m.name}</div>
                    <div className="text-[11px] text-muted">
                      {m.email}
                      {m.phone ? ` · ${m.phone}` : ""}
                      {m.invite_sent_at && (rowStatus === "invited" || rowStatus === "invite_expired")
                        ? ` · Sent ${new Date(m.invite_sent_at).toLocaleString()}`
                        : ""}
                    </div>
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="font-mono text-xs text-ink">{m.department}</div>
                    <div className="text-[11px] capitalize text-muted">{m.role}</div>
                  </td>
                  <td className="px-3 py-2.5 font-mono text-xs text-ink">
                    {m.languages.join(", ")}
                  </td>
                  <td className="px-3 py-2.5">
                    <Badge tone={AVAIL_BADGE[m.availability].tone}>
                      {AVAIL_BADGE[m.availability].label}
                    </Badge>
                  </td>
                  <td className="px-3 py-2.5 font-mono tabular-nums text-xs text-ink">
                    {m.active_tasks} / {m.capacity}
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="flex flex-wrap gap-1">
                      <Badge
                        tone={
                          rowStatus === "active"
                            ? "success"
                            : rowStatus === "invited"
                              ? "gold"
                              : "danger"
                        }
                      >
                        {rowStatus.replace("_", " ")}
                      </Badge>
                      {m.email_status === "failed" && (
                        <Badge tone="danger">email failed</Badge>
                      )}
                    </div>
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="flex flex-wrap justify-end gap-1.5">
                      {(rowStatus === "invited" || rowStatus === "invite_expired") && (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => void handleResendInvite(m)}
                          className="border-line text-ink"
                        >
                          <Send className="h-3.5 w-3.5" />
                          <span>Resend</span>
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => openShiftEditor(m)}
                        className="border-line text-ink"
                      >
                        <Calendar className="h-3.5 w-3.5" />
                        <span>Shifts</span>
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => void handleResetPassword(m)}
                        className="border-line text-ink"
                      >
                        <KeyRound className="h-3.5 w-3.5" />
                        <span>Reset</span>
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => void handleToggleActive(m)}
                        className="border-line text-ink"
                      >
                        {m.active ? (
                          <>
                            <UserX className="h-3.5 w-3.5 text-danger" />
                            <span>Deactivate</span>
                          </>
                        ) : (
                          <>
                            <UserCheck className="h-3.5 w-3.5 text-success" />
                            <span>Reactivate</span>
                          </>
                        )}
                      </Button>
                    </div>
                  </td>
                </tr>
                  );
                })}
            </tbody>
          </Table>
        )}
      </Card>

      {/* Create Staff Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Add team member"
        subtitle="Send an email invite so the staff member can set their own password."
      >
        <form onSubmit={(e) => void handleCreateStaff(e)} className="space-y-3.5">
          <Input
            label="Full name"
            tone="dark"
            required
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="Amina Al Qasimi"
          />
          <Input
            label="Email"
            tone="dark"
            type="email"
            required
            value={newEmail}
            onChange={(e) => setNewEmail(e.target.value)}
            placeholder="amina@tamam.hotel"
          />
          <Input
            label="Phone (optional)"
            tone="dark"
            value={newPhone}
            onChange={(e) => setNewPhone(e.target.value)}
            placeholder="+971 50 123 4567"
          />
          <div className="grid grid-cols-2 gap-3">
            <Select
              label="Department"
              tone="dark"
              value={newDept}
              onChange={(e) => setNewDept(e.target.value as Department)}
            >
              {DEPARTMENTS.map((d) => (
                <option key={d} value={d}>
                  {d.replace("_", " ")}
                </option>
              ))}
            </Select>
            <Select
              label="Role"
              tone="dark"
              value={newRole}
              onChange={(e) => setNewRole(e.target.value as "staff" | "supervisor")}
            >
              <option value="staff">Staff</option>
              <option value="supervisor">Supervisor</option>
            </Select>
          </div>
          <div>
            <div className="mb-1.5 text-xs font-medium text-slate-300">Working languages</div>
            <div className="flex flex-wrap gap-1.5">
              {LANGUAGES.map((lang) => (
                <button
                  key={lang}
                  type="button"
                  onClick={() => toggleLang(lang)}
                  className={`rounded-lg border px-2.5 py-1 text-xs font-mono uppercase transition ${
                    newLangs.includes(lang)
                      ? "border-gold-500 bg-gold-500 text-navy-950 font-semibold"
                      : "border-gold-500/30 bg-navy-950 text-slate-300"
                  }`}
                >
                  {lang}
                </button>
              ))}
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={creating}>
              {creating ? "Sending invite..." : "Send invite"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Edit Shifts Modal */}
      <Modal
        open={Boolean(shiftMember)}
        onClose={() => setShiftMember(null)}
        title={`Shifts · ${shiftMember?.name ?? ""}`}
        subtitle="Weekly recurring pattern and one-off shifts."
      >
        {shiftMember && (
          <div className="space-y-4">
            <div>
              <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-gold-300">
                Weekly pattern
              </div>
              <div className="space-y-1.5">
                {WEEKDAYS.map((day) => (
                  <div key={day} className="flex items-center justify-between gap-2 text-xs">
                    <span className="w-10 font-mono uppercase text-slate-300">{day}</span>
                    <div className="flex gap-1.5">
                      {SHIFTS.map((sh) => {
                        const active = (weeklyDraft[day] || []).includes(sh);
                        return (
                          <button
                            key={sh}
                            type="button"
                            onClick={() => toggleWeeklyShift(day, sh)}
                            className={`rounded-lg border px-2.5 py-1 capitalize transition ${
                              active
                                ? "border-gold-500 bg-gold-500 text-navy-950 font-semibold"
                                : "border-gold-500/25 bg-navy-950 text-slate-300"
                            }`}
                          >
                            {sh}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
              <Button
                size="sm"
                disabled={savingShifts}
                onClick={() => void handleSaveWeeklyShifts()}
                className="mt-3 w-full"
              >
                {savingShifts ? "Saving..." : "Save weekly pattern"}
              </Button>
            </div>

            <div className="border-t border-gold-500/20 pt-3">
              <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-gold-300">
                One-off shifts
              </div>
              <div className="flex gap-2">
                <input
                  type="date"
                  value={oneOffDate}
                  onChange={(e) => setOneOffDate(e.target.value)}
                  className="rounded-lg border border-gold-500/30 bg-navy-950 px-2.5 py-1.5 text-xs text-ivory"
                />
                <select
                  value={oneOffShift}
                  onChange={(e) =>
                    setOneOffShift(e.target.value as "morning" | "evening" | "night")
                  }
                  className="rounded-lg border border-gold-500/30 bg-navy-950 px-2.5 py-1.5 text-xs text-ivory"
                >
                  {SHIFTS.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
                <Button size="sm" disabled={savingShifts} onClick={() => void handleAddOneOffShift()}>
                  <Plus className="h-3.5 w-3.5" />
                </Button>
              </div>
              {shiftMember.one_off_shifts.length > 0 && (
                <ul className="mt-2 space-y-1 text-xs">
                  {shiftMember.one_off_shifts.map((s) => (
                    <li
                      key={`${s.date}-${s.shift}`}
                      className="flex items-center justify-between rounded-lg border border-gold-500/20 bg-navy-950/70 px-2.5 py-1.5"
                    >
                      <span className="font-mono">
                        {s.date} · {s.shift}
                      </span>
                      <button
                        type="button"
                        onClick={() => void handleRemoveOneOffShift(s.date, s.shift)}
                        className="text-rose-300 hover:underline"
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
