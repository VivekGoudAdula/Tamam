import { useCallback, useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { ApiError, apiRequest } from "../lib/api";
import { formatFeasibility, isTaskOverdue, type TaskItem } from "../types/tasks";

/**
 * Staff workspace showing assigned tasks with Acknowledge and Complete actions.
 */
export function StaffPage() {
  const { user, logout } = useAuth();
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [hideEnglish, setHideEnglish] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadTasks = useCallback(async () => {
    try {
      const data = await apiRequest<TaskItem[]>("/tasks");
      setTasks(data);
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, []);

  useEffect(() => {
    void loadTasks();
    const timer = window.setInterval(() => {
      void loadTasks();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [loadTasks]);

  async function handleAction(taskId: string, action: "acknowledge" | "complete") {
    setBusyId(taskId);
    setError(null);
    try {
      const note = notes[taskId]?.trim() || undefined;
      await apiRequest<TaskItem>(`/tasks/${taskId}/${action}`, {
        method: "POST",
        body: JSON.stringify({ note }),
      });
      await loadTasks();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Action failed");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <main className="min-h-screen p-6">
      <div className="mx-auto max-w-3xl space-y-6">
        <header className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-900 p-5">
          <div>
            <div className="flex items-center gap-3">
              <h1 className="text-xl font-semibold tracking-tight text-white">Tamam</h1>
              <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium uppercase text-emerald-400">
                {user?.role}
              </span>
            </div>
            <p className="mt-1 text-sm text-slate-400">
              {user?.name} · {user?.department ?? "Staff"}
            </p>
          </div>

          <button
            type="button"
            onClick={logout}
            className="rounded-lg bg-slate-800 px-4 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-700"
          >
            Log out
          </button>
        </header>

        <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-white">My tasks</h2>
            <button
              type="button"
              onClick={() => setHideEnglish((prev) => !prev)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1 text-xs text-slate-300 hover:bg-slate-800"
            >
              {hideEnglish ? "Show English" : "Hide English"}
            </button>
          </div>
          {error && (
            <p className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
              {error}
            </p>
          )}

          {tasks.length === 0 ? (
            <p className="mt-4 text-sm text-slate-400">No tasks assigned to you.</p>
          ) : (
            <ul className="mt-4 space-y-3">
              {tasks.map((task) => {
                const overdue = isTaskOverdue(task);
                return (
                  <li
                    key={task.id}
                    className="rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-sm"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        {task.instruction ? (
                          <div className="space-y-1">
                            <p
                              dir="auto"
                              className="whitespace-pre-line text-base font-medium text-white"
                            >
                              {task.instruction.local}
                            </p>
                            {!hideEnglish && task.instruction.language !== "en" && (
                              <p className="whitespace-pre-line text-xs text-slate-400">
                                {task.instruction.en}
                              </p>
                            )}
                          </div>
                        ) : (
                          <>
                            <p className="font-medium text-slate-100">{task.title}</p>
                            {task.description && (
                              <p className="mt-1 text-xs text-slate-400">{task.description}</p>
                            )}
                          </>
                        )}
                      </div>
                      <div className="flex items-center gap-2">
                        {task.instruction?.auto_translated && (
                          <span className="rounded-full bg-sky-500/20 px-2 py-0.5 text-[11px] font-medium text-sky-300">
                            auto-translated
                          </span>
                        )}
                        {task.instruction?.translation_unavailable && (
                          <span className="rounded-full bg-amber-500/20 px-2 py-0.5 text-[11px] font-medium text-amber-300">
                            translation unavailable
                          </span>
                        )}
                        {overdue && (
                          <span className="rounded-full bg-rose-500/20 px-2 py-0.5 text-xs font-medium text-rose-300">
                            Overdue
                          </span>
                        )}
                        <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs font-medium capitalize text-emerald-400">
                          {task.status}
                        </span>
                      </div>
                    </div>

                    <div className="mt-2 flex flex-wrap gap-4 text-xs text-slate-400">
                      <span>Room: {task.room ?? "—"}</span>
                      <span>Priority: {task.priority}</span>
                      <span>Ack due: {new Date(task.ack_due_at).toLocaleTimeString()}</span>
                    </div>

                    {(task.reminders ?? 0) > 0 && (
                      <div className="mt-2 rounded border border-amber-500/40 bg-amber-500/15 px-2.5 py-1 text-xs font-medium text-amber-300">
                        Reminder #{task.reminders}: Please acknowledge or complete this task.
                      </div>
                    )}

                    {formatFeasibility(task.feasibility) && (
                      <div className="mt-2 rounded border border-slate-800 bg-slate-900/70 px-2.5 py-1 text-xs text-amber-300">
                        Feasibility: {formatFeasibility(task.feasibility)}
                      </div>
                    )}

                    {task.status === "assigned" && (
                      <div className="mt-3">
                        <button
                          type="button"
                          disabled={busyId === task.id}
                          onClick={() => void handleAction(task.id, "acknowledge")}
                          className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                        >
                          Acknowledge
                        </button>
                      </div>
                    )}

                    {task.status === "acknowledged" && (
                      <div className="mt-3 flex flex-wrap items-center gap-2">
                        <input
                          type="text"
                          value={notes[task.id] ?? ""}
                          onChange={(e) =>
                            setNotes((prev) => ({ ...prev, [task.id]: e.target.value }))
                          }
                          placeholder="Optional completion note"
                          className="min-w-[200px] flex-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                        />
                        <button
                          type="button"
                          disabled={busyId === task.id}
                          onClick={() => void handleAction(task.id, "complete")}
                          className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                        >
                          Complete
                        </button>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>
    </main>
  );
}
