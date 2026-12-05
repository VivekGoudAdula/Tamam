import { useCallback, useEffect, useState, type FormEvent } from "react";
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
  "assigned",
  "acknowledged",
  "completed",
  "cancelled",
];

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
 * Manager task board with status columns, create form, shift-aware assign, and 5s polling.
 */
export function TaskBoardTab() {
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
      <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <h2 className="text-base font-semibold text-white">Create task</h2>
        <form
          onSubmit={(e) => void handleCreate(e)}
          className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6"
        >
          <input
            type="text"
            required
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Title"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none lg:col-span-2"
          />
          <input
            type="text"
            value={room}
            onChange={(e) => setRoom(e.target.value)}
            placeholder="Room (e.g. 305)"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
          />
          <select
            value={department}
            onChange={(e) => setDepartment(e.target.value as Department)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-emerald-500 focus:outline-none"
          >
            {DEPARTMENTS.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
          <select
            value={priority}
            onChange={(e) => setPriority(e.target.value as TaskPriority)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-emerald-500 focus:outline-none"
          >
            {PRIORITIES.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
          <button
            type="submit"
            disabled={creating}
            className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            {creating ? "Creating..." : "Create"}
          </button>
          <input
            type="text"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Description (optional)"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none sm:col-span-2 lg:col-span-6"
          />
        </form>
        {error && (
          <p className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
            {error}
          </p>
        )}
      </section>

      <section className="grid grid-cols-1 gap-4 lg:grid-cols-5">
        {STATUS_COLUMNS.map((colStatus) => {
          const columnTasks = tasks.filter((t) => t.status === colStatus);
          return (
            <div
              key={colStatus}
              className="flex flex-col rounded-xl border border-slate-800 bg-slate-900 p-3"
            >
              <div className="mb-3 flex items-center justify-between border-b border-slate-800 pb-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  {colStatus}
                </h3>
                <span className="rounded-full bg-slate-800 px-2 py-0.5 font-mono text-xs text-slate-300">
                  {columnTasks.length}
                </span>
              </div>

              <div className="space-y-3">
                {columnTasks.length === 0 ? (
                  <p className="py-4 text-center text-xs text-slate-500">Empty</p>
                ) : (
                  columnTasks.map((task) => {
                    const deptStaff = staff.filter((s) => s.department === task.department);
                    const overdue = isTaskOverdue(task);
                    return (
                      <div
                        key={task.id}
                        className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <span className="font-medium text-slate-100">{task.title}</span>
                          <div className="flex shrink-0 flex-wrap justify-end gap-1">
                            {task.escalated && (
                              <span className="rounded-full bg-rose-600 px-2 py-0.5 text-[10px] font-semibold uppercase text-white">
                                escalated
                              </span>
                            )}
                            {overdue && (
                              <span className="rounded-full bg-rose-500/20 px-2 py-0.5 text-[10px] font-semibold uppercase text-rose-300">
                                Overdue
                              </span>
                            )}
                          </div>
                        </div>

                        {((task.reminders ?? 0) > 0 ||
                          (task.reassign_count ?? 0) > 0 ||
                          (task.reopen_count ?? 0) > 0 ||
                          task.reopened_by_guest ||
                          (task.verification && task.verification !== "none")) && (
                          <div className="flex flex-wrap gap-1.5">
                            {(task.reminders ?? 0) > 0 && (
                              <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                                reminded x{task.reminders}
                              </span>
                            )}
                            {(task.reassign_count ?? 0) > 0 && (
                              <span className="rounded bg-sky-500/20 px-1.5 py-0.5 text-[10px] font-medium text-sky-300">
                                reassigned x{task.reassign_count}
                              </span>
                            )}
                            {(task.reopen_count ?? 0) > 0 && (
                              <span className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-medium text-rose-300">
                                reopen x{task.reopen_count}
                              </span>
                            )}
                            {task.reopened_by_guest && (
                              <span className="rounded bg-rose-600/30 px-1.5 py-0.5 text-[10px] font-medium text-rose-200">
                                reopened by guest
                              </span>
                            )}
                            {task.verification && task.verification !== "none" && (
                              <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
                                {task.verification === "confirmed" ? "verified" : task.verification}
                              </span>
                            )}
                          </div>
                        )}

                        <div className="space-y-0.5 text-[11px] text-slate-400">
                          <div>
                            {task.department} · {task.priority}
                            {task.room ? ` · Room ${task.room}` : ""}
                          </div>
                          {task.assigned_to_name && (
                            <div className="text-slate-300">Assigned: {task.assigned_to_name}</div>
                          )}
                          {task.assignee_history && task.assignee_history.length > 0 && (
                            <div className="text-[10px] text-slate-500">
                              History:{" "}
                              {task.assignee_history.map((h) => h.staff_name).join(" → ")}
                            </div>
                          )}
                          <div>Ack due: {new Date(task.ack_due_at).toLocaleTimeString()}</div>
                          {formatFeasibility(task.feasibility) && (
                            <div className="rounded border border-slate-800 bg-slate-900/80 px-2 py-1 text-[10px] text-amber-300">
                              Feasibility: {formatFeasibility(task.feasibility)}
                            </div>
                          )}
                          {(task.note_en || task.note) && (
                            <div className="rounded border border-slate-800 bg-slate-900/80 px-2 py-1 text-[10px] text-slate-300">
                              <div>Note: {task.note_en || task.note}</div>
                              {task.note_en && task.note && task.note_en !== task.note && (
                                <div dir="auto" className="mt-0.5 text-slate-500">
                                  Original: {task.note}
                                </div>
                              )}
                            </div>
                          )}
                        </div>

                        {(task.status === "open" || task.status === "assigned") &&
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
                                className="min-w-0 flex-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-200"
                              >
                                {deptStaff.map((member) => (
                                  <option key={member.id} value={member.id}>
                                    {member.name}
                                    {onShiftEmails.has(member.email) ? " (on shift)" : ""}
                                  </option>
                                ))}
                              </select>
                              <button
                                type="button"
                                disabled={busyId === task.id}
                                onClick={() => void handleAssign(task.id, deptStaff[0]?.id)}
                                className="rounded bg-slate-800 px-2 py-1 text-[11px] font-medium text-white hover:bg-slate-700"
                              >
                                Assign
                              </button>
                            </div>
                          )}

                        <div className="flex flex-wrap gap-1.5 pt-1">
                          {task.status === "assigned" && (
                            <button
                              type="button"
                              disabled={busyId === task.id}
                              onClick={() => void handleTransition(task.id, "acknowledge")}
                              className="rounded bg-emerald-700 px-2 py-1 text-[11px] text-white hover:bg-emerald-600"
                            >
                              Acknowledge
                            </button>
                          )}
                          {task.status === "acknowledged" && (
                            <button
                              type="button"
                              disabled={busyId === task.id}
                              onClick={() => void handleTransition(task.id, "complete")}
                              className="rounded bg-emerald-700 px-2 py-1 text-[11px] text-white hover:bg-emerald-600"
                            >
                              Complete
                            </button>
                          )}
                          {(task.status === "open" ||
                            task.status === "assigned" ||
                            task.status === "acknowledged") && (
                            <button
                              type="button"
                              disabled={busyId === task.id}
                              onClick={() => void handleTransition(task.id, "cancel")}
                              className="rounded bg-rose-900/70 px-2 py-1 text-[11px] text-rose-200 hover:bg-rose-800"
                            >
                              Cancel
                            </button>
                          )}
                          {task.status === "completed" && (
                            <button
                              type="button"
                              disabled={busyId === task.id}
                              onClick={() => void handleTransition(task.id, "reopen")}
                              className="rounded bg-amber-700 px-2 py-1 text-[11px] text-white hover:bg-amber-600"
                            >
                              Reopen
                            </button>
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
