import {
  BedDouble,
  Clock,
  ConciergeBell,
  Shield,
  Utensils,
  Wrench,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Badge, Button, Card, EmptyState, Input, Select, Toast } from "../ui";
import { ApiError, apiRequest } from "../../lib/api";
import {
  formatFeasibility,
  isTaskOverdue,
  type Department,
  type TaskItem,
  type TaskPriority,
  type TaskStatus,
} from "../../types/tasks";

interface StaffMember {
  id: string;
  name: string;
  email: string;
  department: Department;
  role: string;
}

interface ShiftEntry {
  date: string;
  shift: "morning" | "evening" | "night";
  department: Department;
  staff_email: string;
}

const DEPARTMENTS: Department[] = [
  "front_desk",
  "housekeeping",
  "engineering",
  "fnb",
  "security",
];
const PRIORITIES: TaskPriority[] = ["low", "normal", "high", "urgent"];
const STATUS_COLUMNS: TaskStatus[] = [
  "open",
  "queued",
  "assigned",
  "acknowledged",
  "completed",
  "cancelled",
];

const PRIORITY_STRIPE: Record<TaskPriority, string> = {
  urgent: "border-l-4 border-l-danger",
  high: "border-l-4 border-l-warning",
  normal: "border-l-4 border-l-royal",
  low: "border-l-4 border-l-muted/50",
};

function DepartmentIcon({ department }: { department: Department }) {
  const cls = "h-3.5 w-3.5 text-gold-700";
  switch (department) {
    case "housekeeping":
      return <BedDouble className={cls} />;
    case "engineering":
      return <Wrench className={cls} />;
    case "fnb":
      return <Utensils className={cls} />;
    case "security":
      return <Shield className={cls} />;
    default:
      return <ConciergeBell className={cls} />;
  }
}

function formatSlaCountdown(ackDueIso: string, status: TaskStatus): string {
  if (status === "completed" || status === "cancelled") {
    return "Closed";
  }
  const diffSec = Math.round((new Date(ackDueIso).getTime() - Date.now()) / 1000);
  if (diffSec <= 0) {
    const overdueMin = Math.max(1, Math.round(Math.abs(diffSec) / 60));
    return `Overdue ${overdueMin}m`;
  }
  if (diffSec < 60) {
    return `${diffSec}s left`;
  }
  return `${Math.ceil(diffSec / 60)}m left`;
}

function getCurrentUtcShift(): "morning" | "evening" | "night" {
  const hour = new Date().getUTCHours();
  if (hour >= 6 && hour < 14) {
    return "morning";
  }
  if (hour >= 14 && hour < 22) {
    return "evening";
  }
  return "night";
}

/**
 * Manager task board with priority stripes, department icons, SLA countdown, and 5s polling.
 */
export function TaskBoardTab({ embedded = false }: { embedded?: boolean }) {
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [staff, setStaff] = useState<StaffMember[]>([]);
  const [onShiftEmails, setOnShiftEmails] = useState<Set<string>>(new Set());
  const [selectedStaff, setSelectedStaff] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [department, setDepartment] = useState<Department>("housekeeping");
  const [priority, setPriority] = useState<TaskPriority>("normal");
  const [room, setRoom] = useState("");
  const [creating, setCreating] = useState(false);

  const loadTasks = useCallback(async () => {
    try {
      const data = await apiRequest<TaskItem[]>("/tasks");
      setTasks(data);
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, []);

  const loadStaffAndShifts = useCallback(async () => {
    try {
      const [staffRes, shiftsRes] = await Promise.all([
        apiRequest<{ items: StaffMember[] }>("/manager/data/staff?limit=100"),
        apiRequest<{ items: ShiftEntry[] }>("/manager/data/shifts?limit=100"),
      ]);
      setStaff(staffRes.items);

      const todayIso = new Date().toISOString().slice(0, 10);
      const currentShift = getCurrentUtcShift();
      const activeEmails = new Set(
        shiftsRes.items
          .filter((s) => s.date === todayIso && s.shift === currentShift)
          .map((s) => s.staff_email),
      );
      setOnShiftEmails(activeEmails);
    } catch {
      // Ignore if sandbox has not been seeded yet.
    }
  }, []);

  useEffect(() => {
    void loadTasks();
    void loadStaffAndShifts();
    const timer = window.setInterval(() => {
      void loadTasks();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [loadTasks, loadStaffAndShifts]);

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setCreating(true);
    setError(null);
    try {
      await apiRequest<TaskItem>("/tasks", {
        method: "POST",
        body: JSON.stringify({
          title: title.trim(),
          description: description.trim(),
          department,
          priority,
          room: room.trim() || null,
        }),
      });
      setTitle("");
      setDescription("");
      setRoom("");
      await loadTasks();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create task");
    } finally {
      setCreating(false);
    }
  }

  async function handleAssign(taskId: string, defaultStaffId: string | undefined) {
    const staffId = selectedStaff[taskId] || defaultStaffId;
    if (!staffId) {
      return;
    }
    setBusyId(taskId);
    setError(null);
    try {
      await apiRequest<TaskItem>(`/tasks/${taskId}/assign`, {
        method: "POST",
        body: JSON.stringify({ staff_id: staffId }),
      });
      await loadTasks();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to assign task");
    } finally {
      setBusyId(null);
    }
  }

  async function handleTransition(
    taskId: string,
    action: "acknowledge" | "complete" | "cancel" | "reopen",
  ) {
    setBusyId(taskId);
    setError(null);
    try {
      await apiRequest<TaskItem>(`/tasks/${taskId}/${action}`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      await loadTasks();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : `Failed to ${action} task`);
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-6">
      {!embedded && (
        <div>
          <h2 className="font-display text-3xl font-semibold text-navy-950">Task Board</h2>
          <p className="mt-1 text-sm text-muted">
            Live cross-department queue with SLA countdowns, shift-aware assignment, and recovery
            tracking.
          </p>
        </div>
      )}

      <Card>
        <h3 className="text-sm font-semibold text-navy-950">Create manual task</h3>
        <form
          onSubmit={(e) => void handleCreate(e)}
          className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6"
        >
          <div className="lg:col-span-2">
            <Input
              type="text"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Task title"
            />
          </div>
          <Input
            type="text"
            value={room}
            onChange={(e) => setRoom(e.target.value)}
            placeholder="Room (e.g. 305)"
          />
          <Select
            value={department}
            onChange={(e) => setDepartment(e.target.value as Department)}
          >
            {DEPARTMENTS.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </Select>
          <Select
            value={priority}
            onChange={(e) => setPriority(e.target.value as TaskPriority)}
          >
            {PRIORITIES.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </Select>
          <Button type="submit" disabled={creating}>
            {creating ? "Creating..." : "Create"}
          </Button>
          <div className="sm:col-span-2 lg:col-span-6">
            <Input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Description (optional)"
            />
          </div>
        </form>
        {error && (
          <div className="mt-3">
            <Toast tone="danger" message={error} />
          </div>
        )}
      </Card>

      <section className="flex flex-col gap-4 lg:flex-row lg:overflow-x-auto lg:pb-2">
        {STATUS_COLUMNS.map((colStatus) => {
          const columnTasks = tasks.filter((t) => t.status === colStatus);
          return (
            <div
              key={colStatus}
              className="flex min-w-0 flex-col rounded-2xl border border-line bg-sand/60 p-3 lg:min-w-[260px] lg:flex-1"
            >
              <div className="mb-3 flex items-center justify-between border-b border-line pb-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-navy-900">
                  {colStatus}
                </h3>
                <Badge tone="navy" className="tabular-nums">
                  {columnTasks.length}
                </Badge>
              </div>

              <div className="space-y-3">
                {columnTasks.length === 0 ? (
                  <EmptyState title="Empty" />
                ) : (
                  columnTasks.map((task) => {
                    const deptStaff = staff.filter((s) => s.department === task.department);
                    const overdue = isTaskOverdue(task);
                    const countdown = formatSlaCountdown(task.ack_due_at, task.status);
                    return (
                      <div
                        key={task.id}
                        className={`animate-slide-in min-w-0 space-y-2.5 overflow-hidden rounded-xl border border-line bg-white p-3 text-xs shadow-sm transition hover:border-gold-500/50 ${PRIORITY_STRIPE[task.priority]}`}
                      >
                        <div className="space-y-1.5">
                          <div className="break-words font-semibold leading-snug text-navy-950">
                            {task.title}
                          </div>
                          {(task.escalated || task.sla_flagged || overdue) && (
                            <div className="flex flex-wrap gap-1">
                              {task.escalated && <Badge tone="danger">escalated</Badge>}
                              {task.sla_flagged && <Badge tone="danger">SLA flagged</Badge>}
                              {overdue && <Badge tone="danger">Overdue</Badge>}
                            </div>
                          )}
                        </div>

                        {((task.reminders ?? 0) > 0 ||
                          (task.reassign_count ?? 0) > 0 ||
                          (task.reopen_count ?? 0) > 0 ||
                          task.reopened_by_guest ||
                          (task.verification && task.verification !== "none")) && (
                          <div className="flex flex-wrap gap-1">
                            {(task.reminders ?? 0) > 0 && (
                              <Badge tone="warning">reminded x{task.reminders}</Badge>
                            )}
                            {(task.reassign_count ?? 0) > 0 && (
                              <Badge tone="navy">reassigned x{task.reassign_count}</Badge>
                            )}
                            {(task.reopen_count ?? 0) > 0 && (
                              <Badge tone="danger">reopen x{task.reopen_count}</Badge>
                            )}
                            {task.reopened_by_guest && (
                              <Badge tone="danger">reopened by guest</Badge>
                            )}
                            {task.verification && task.verification !== "none" && (
                              <Badge
                                tone={
                                  task.verification === "confirmed" ? "success" : "neutral"
                                }
                              >
                                {task.verification === "confirmed"
                                  ? "verified"
                                  : task.verification}
                              </Badge>
                            )}
                          </div>
                        )}

                        <div className="space-y-1 text-[11px] text-muted">
                          <div className="flex flex-wrap items-center justify-between gap-1.5">
                            <span className="inline-flex min-w-0 items-center gap-1 font-medium text-ink">
                              <DepartmentIcon department={task.department} />
                              <span className="truncate">{task.department}</span>
                              {task.room ? ` · Room ${task.room}` : ""}
                            </span>
                            <span className="shrink-0 uppercase">{task.priority}</span>
                          </div>
                          <div className="inline-flex items-center gap-1 font-mono tabular-nums">
                            <Clock className="h-3 w-3" />
                            <span>{countdown}</span>
                          </div>
                          {task.assigned_to_name && (
                            <div className="flex items-center gap-1.5 text-ink">
                              <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-navy-900 text-[9px] font-semibold text-gold-300">
                                {task.assigned_to_name
                                  .split(" ")
                                  .filter(Boolean)
                                  .slice(0, 2)
                                  .map((part) => part[0]?.toUpperCase() ?? "")
                                  .join("")}
                              </span>
                              <span>Assigned: {task.assigned_to_name}</span>
                            </div>
                          )}
                          {task.assignee_history && task.assignee_history.length > 0 && (
                            <div className="text-[10px] text-muted">
                              History:{" "}
                              {task.assignee_history.map((h) => h.staff_name).join(" → ")}
                            </div>
                          )}
                          {formatFeasibility(task.feasibility) && (
                            <div className="rounded-lg border border-gold-500/30 bg-sand/70 px-2 py-1 text-[10px] text-gold-700">
                              Feasibility: {formatFeasibility(task.feasibility)}
                            </div>
                          )}
                          {(task.note_en || task.note) && (
                            <div className="rounded-lg border border-line bg-ivory px-2 py-1 text-[10px] text-ink">
                              <div>Note: {task.note_en || task.note}</div>
                              {task.note_en && task.note && task.note_en !== task.note && (
                                <div dir="auto" className="mt-0.5 text-muted">
                                  Original: {task.note}
                                </div>
                              )}
                            </div>
                          )}
                        </div>

                        {(task.status === "open" ||
                          task.status === "queued" ||
                          task.status === "assigned") &&
                          deptStaff.length > 0 && (
                            <div className="flex gap-1.5 pt-1">
                              <select
                                value={selectedStaff[task.id] ?? deptStaff[0]?.id ?? ""}
                                onChange={(e) =>
                                  setSelectedStaff((prev) => ({
                                    ...prev,
                                    [task.id]: e.target.value,
                                  }))
                                }
                                className="min-w-0 flex-1 rounded-lg border border-line bg-ivory px-2 py-1 text-[11px] text-ink"
                              >
                                {deptStaff.map((member) => (
                                  <option key={member.id} value={member.id}>
                                    {member.name}
                                    {onShiftEmails.has(member.email) ? " (on shift)" : ""}
                                  </option>
                                ))}
                              </select>
                              <Button
                                size="sm"
                                variant="secondary"
                                disabled={busyId === task.id}
                                onClick={() => void handleAssign(task.id, deptStaff[0]?.id)}
                                className="border-navy-800 px-2 py-1 text-[11px] text-navy-900"
                              >
                                Assign
                              </Button>
                            </div>
                          )}

                        <div className="flex flex-wrap gap-1.5 pt-1">
                          {task.status === "assigned" && (
                            <Button
                              size="sm"
                              disabled={busyId === task.id}
                              onClick={() => void handleTransition(task.id, "acknowledge")}
                              className="px-2 py-1 text-[11px]"
                            >
                              Acknowledge
                            </Button>
                          )}
                          {task.status === "acknowledged" && (
                            <Button
                              size="sm"
                              disabled={busyId === task.id}
                              onClick={() => void handleTransition(task.id, "complete")}
                              className="bg-success border-success text-white hover:bg-success/90 px-2 py-1 text-[11px]"
                            >
                              Complete
                            </Button>
                          )}
                          {(task.status === "open" ||
                            task.status === "assigned" ||
                            task.status === "acknowledged") && (
                            <Button
                              size="sm"
                              variant="secondary"
                              disabled={busyId === task.id}
                              onClick={() => void handleTransition(task.id, "cancel")}
                              className="border-danger/40 text-danger hover:bg-danger/10 px-2 py-1 text-[11px]"
                            >
                              Cancel
                            </Button>
                          )}
                          {task.status === "completed" && (
                            <Button
                              size="sm"
                              variant="secondary"
                              disabled={busyId === task.id}
                              onClick={() => void handleTransition(task.id, "reopen")}
                              className="border-warning/50 text-warning hover:bg-warning/10 px-2 py-1 text-[11px]"
                            >
                              Reopen
                            </Button>
                          )}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          );
        })}
      </section>
    </div>
  );
}
