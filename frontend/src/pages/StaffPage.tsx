import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  BellRing,
  CheckCircle2,
  Clock,
  Eye,
  EyeOff,
  LogOut,
  ShieldAlert,
} from "lucide-react";
import { Badge, Card, EmptyState, Skeleton, ThemeToggle, Toast } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { ApiError, apiRequest } from "../lib/api";
import {
  formatFeasibility,
  isTaskOverdue,
  type TaskItem,
  type TaskPriority,
} from "../types/tasks";

const PRIORITY_RANK: Record<TaskPriority, number> = {
  urgent: 0,
  high: 1,
  normal: 2,
  low: 3,
};

const PRIORITY_STRIPE: Record<TaskPriority, string> = {
  urgent: "border-s-4 border-s-danger",
  high: "border-s-4 border-s-warning",
  normal: "border-s-4 border-s-gold-500",
  low: "border-s-4 border-s-line",
};

function formatSlaCountdown(ackDueAt: string, status: TaskItem["status"], nowMs: number): {
  label: string;
  overdue: boolean;
} {
  if (status === "completed" || status === "cancelled") {
    return { label: status === "completed" ? "Completed" : "Cancelled", overdue: false };
  }
  const diffSec = Math.round((new Date(ackDueAt).getTime() - nowMs) / 1000);
  const absSec = Math.abs(diffSec);
  const mins = Math.floor(absSec / 60);
  const secs = absSec % 60;
  const formatted = mins > 0 ? `${mins}m ${String(secs).padStart(2, "0")}s` : `${secs}s`;
  if (diffSec < 0) {
    return { label: `Overdue by ${formatted}`, overdue: true };
  }
  return { label: `SLA due in ${formatted}`, overdue: false };
}

/**
 * Mobile-first Staff workspace showing urgency-sorted tasks with Acknowledge and Complete actions.
 */
export function StaffPage() {
  const { user, logout } = useAuth();
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [hideEnglish, setHideEnglish] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [loadingInitial, setLoadingInitial] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const loadTasks = useCallback(async () => {
    try {
      const data = await apiRequest<TaskItem[]>("/tasks");
      setTasks(data);
    } catch {
      // 401 handled globally by AuthProvider.
    }
  }, []);

  useEffect(() => {
    let active = true;
    void loadTasks().finally(() => {
      if (active) {
        setLoadingInitial(false);
      }
    });

    const pollTimer = window.setInterval(() => {
      void loadTasks();
    }, 5000);
    const clockTimer = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1000);

    return () => {
      active = false;
      window.clearInterval(pollTimer);
      window.clearInterval(clockTimer);
    };
  }, [loadTasks]);

  const sortedTasks = useMemo(() => {
    return [...tasks].sort((a, b) => {
      const aDone = a.status === "completed" || a.status === "cancelled";
      const bDone = b.status === "completed" || b.status === "cancelled";
      if (aDone !== bDone) {
        return aDone ? 1 : -1;
      }

      const aOverdue = isTaskOverdue(a);
      const bOverdue = isTaskOverdue(b);
      if (aOverdue !== bOverdue) {
        return aOverdue ? -1 : 1;
      }

      const rankDiff = PRIORITY_RANK[a.priority] - PRIORITY_RANK[b.priority];
      if (rankDiff !== 0) {
        return rankDiff;
      }

      return new Date(a.ack_due_at).getTime() - new Date(b.ack_due_at).getTime();
    });
  }, [tasks]);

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
    <div className="min-h-[100dvh] bg-sand/70 text-ink">
      <div className="mx-auto flex min-h-[100dvh] w-full max-w-[430px] flex-col bg-ivory shadow-royal-lg sm:border-x sm:border-line">
        {/* Sticky Mobile Header */}
        <header className="sticky top-0 z-30 border-b border-gold-500/30 bg-navy-950 px-4 pb-3 pt-[calc(0.75rem+env(safe-area-inset-top))] text-ivory">
          <div className="flex items-start justify-between gap-2">
            <div className="flex min-w-0 items-center gap-2.5">
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-gold-500/40 bg-navy-900 text-xs font-semibold text-gold-300">
                {(user?.name ?? "S")
                  .split(" ")
                  .filter(Boolean)
                  .slice(0, 2)
                  .map((p) => p[0]?.toUpperCase() ?? "")
                  .join("")}
              </span>
              <div className="min-w-0">
                <span className="font-display text-lg font-semibold tracking-wide text-gold-300">
                  Al Noor Grand Dubai
                </span>
                <p className="mt-0.5 truncate text-xs text-ivory/80">
                  {user?.name ?? "Staff"} ·{" "}
                  <span className="capitalize">
                    {user?.department ? user.department.replace("_", " ") : "Staff"}
                  </span>
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <ThemeToggle
                compact
                className="border-gold-500/30 bg-navy-900 text-ivory hover:bg-navy-800"
              />
              <button
                type="button"
                onClick={logout}
                aria-label="Log out"
                className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1.5 rounded-xl border border-gold-500/30 bg-navy-900 px-3 text-xs font-medium text-ivory transition hover:bg-navy-800"
              >
                <LogOut className="h-4 w-4 text-gold-300" />
                <span>Log out</span>
              </button>
            </div>
          </div>

          <div className="mt-2.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h1 className="text-sm font-semibold text-ivory">My tasks</h1>
              <span className="rounded-full bg-gold-500 px-2 py-0.5 text-[11px] font-bold tabular-nums text-navy-950">
                {tasks.length}
              </span>
            </div>

            <button
              type="button"
              onClick={() => setHideEnglish((prev) => !prev)}
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-gold-500/35 bg-navy-900 px-3 text-xs font-medium text-ivory transition hover:bg-navy-800"
            >
              {hideEnglish ? (
                <>
                  <Eye className="h-3.5 w-3.5 text-gold-300" />
                  <span>Show English</span>
                </>
              ) : (
                <>
                  <EyeOff className="h-3.5 w-3.5 text-gold-300" />
                  <span>Hide English</span>
                </>
              )}
            </button>
          </div>
        </header>

        {/* Main Content */}
        <main className="flex-1 space-y-3.5 px-4 py-4 pb-[calc(1rem+env(safe-area-inset-bottom))]">
          {error && <Toast tone="danger" message={error} />}

          {loadingInitial ? (
            <div className="space-y-3">
              <Skeleton className="h-44 w-full rounded-2xl" />
              <Skeleton className="h-44 w-full rounded-2xl" />
              <Skeleton className="h-36 w-full rounded-2xl" />
            </div>
          ) : sortedTasks.length === 0 ? (
            <EmptyState
              title="No tasks assigned"
              description="You are all caught up. New guest or manager assignments will appear here automatically."
            />
          ) : (
            <ul className="space-y-3.5">
              {sortedTasks.map((task) => {
                const overdue = isTaskOverdue(task);
                const sla = formatSlaCountdown(task.ack_due_at, task.status, nowMs);
                const feasibilityText = formatFeasibility(task.feasibility);

                return (
                  <li key={task.id} className="animate-slide-in">
                    <Card
                      className={`border-line bg-white p-4 ${PRIORITY_STRIPE[task.priority]}`}
                    >
                      {/* Top badges + Room */}
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="rounded-lg bg-navy-900 px-2.5 py-1 text-xs font-semibold text-gold-300">
                            Room {task.room ?? "—"}
                          </span>
                          <Badge
                            tone={
                              task.priority === "urgent"
                                ? "danger"
                                : task.priority === "high"
                                  ? "warning"
                                  : "neutral"
                            }
                          >
                            {task.priority}
                          </Badge>
                        </div>

                        <div className="flex flex-wrap items-center gap-1.5">
                          {overdue && <Badge tone="danger">Overdue</Badge>}
                          <Badge
                            tone={
                              task.status === "completed"
                                ? "success"
                                : task.status === "acknowledged"
                                  ? "gold"
                                  : "navy"
                            }
                          >
                            {task.status}
                          </Badge>
                        </div>
                      </div>

                      {/* Instruction in staff's working language (large) + English below */}
                      <div className="mt-3 space-y-2">
                        {task.instruction ? (
                          <>
                            <p
                              dir="auto"
                              lang={task.instruction.language}
                              className="whitespace-pre-line text-lg font-semibold leading-relaxed text-ink"
                            >
                              {task.instruction.local}
                            </p>

                            {!hideEnglish && task.instruction.language !== "en" && (
                              <p className="whitespace-pre-line border-t border-line pt-2 text-sm leading-relaxed text-muted">
                                {task.instruction.en}
                              </p>
                            )}

                            <div className="flex flex-wrap gap-1.5">
                              {task.instruction.auto_translated && (
                                <Badge tone="gold">auto-translated</Badge>
                              )}
                              {task.instruction.translation_unavailable && (
                                <Badge tone="warning">translation unavailable</Badge>
                              )}
                            </div>
                          </>
                        ) : (
                          <>
                            <p className="text-lg font-semibold leading-snug text-ink">
                              {task.title}
                            </p>
                            {task.description && (
                              <p className="text-sm leading-relaxed text-muted">
                                {task.description}
                              </p>
                            )}
                          </>
                        )}
                      </div>

                      {/* SLA Countdown */}
                      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-ivory px-3 py-2 text-xs">
                        <span
                          className={`inline-flex items-center gap-1.5 font-semibold tabular-nums ${
                            sla.overdue ? "text-danger" : "text-ink"
                          }`}
                        >
                          <Clock
                            className={`h-3.5 w-3.5 ${
                              sla.overdue ? "text-danger" : "text-gold-700"
                            }`}
                          />
                          <span>{sla.label}</span>
                        </span>
                        <span className="tabular-nums text-muted">
                          Due {new Date(task.ack_due_at).toLocaleTimeString([], {
                            hour: "2-digit",
                            minute: "2-digit",
                          })}
                        </span>
                      </div>

                      {/* Reminder Banner */}
                      {(task.reminders ?? 0) > 0 && (
                        <div
                          role="alert"
                          className="mt-2.5 flex items-start gap-2 rounded-xl border border-warning/40 bg-warning/10 px-3 py-2.5 text-xs font-semibold text-warning"
                        >
                          <BellRing className="mt-0.5 h-4 w-4 shrink-0" />
                          <span>
                            Reminder #{task.reminders}: Please acknowledge or complete this task.
                          </span>
                        </div>
                      )}

                      {/* Feasibility Note */}
                      {feasibilityText && (
                        <div className="mt-2.5 flex items-start gap-2 rounded-xl border border-line bg-sand/70 px-3 py-2 text-xs text-ink">
                          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
                          <span>
                            <strong className="font-semibold">Feasibility: </strong>
                            {feasibilityText}
                          </span>
                        </div>
                      )}

                      {/* Big Touch-Friendly Actions */}
                      {task.status === "assigned" && (
                        <div className="mt-3.5">
                          <button
                            type="button"
                            disabled={busyId === task.id}
                            onClick={() => void handleAction(task.id, "acknowledge")}
                            className="inline-flex min-h-[48px] w-full items-center justify-center gap-2 rounded-xl bg-navy-900 px-4 py-3 text-sm font-semibold text-gold-300 shadow-sm transition hover:bg-navy-800 disabled:opacity-50"
                          >
                            <CheckCircle2 className="h-4 w-4" />
                            <span>Acknowledge</span>
                          </button>
                        </div>
                      )}

                      {task.status === "acknowledged" && (
                        <div className="mt-3.5 space-y-2.5">
                          <input
                            type="text"
                            dir="auto"
                            value={notes[task.id] ?? ""}
                            onChange={(e) =>
                              setNotes((prev) => ({ ...prev, [task.id]: e.target.value }))
                            }
                            placeholder="Optional completion note (any language)"
                            className="min-h-[44px] w-full rounded-xl border border-line bg-ivory px-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus:border-gold-700 focus:outline-none"
                          />
                          <button
                            type="button"
                            disabled={busyId === task.id}
                            onClick={() => void handleAction(task.id, "complete")}
                            className="inline-flex min-h-[48px] w-full items-center justify-center gap-2 rounded-xl bg-success px-4 py-3 text-sm font-semibold text-white shadow-sm transition hover:opacity-95 disabled:opacity-50"
                          >
                            <CheckCircle2 className="h-4 w-4" />
                            <span>Complete</span>
                          </button>
                        </div>
                      )}

                      {task.status === "open" && (
                        <div className="mt-3 flex items-center gap-1.5 text-xs text-muted">
                          <AlertTriangle className="h-3.5 w-3.5 text-warning" />
                          <span>Awaiting assignment</span>
                        </div>
                      )}
                    </Card>
                  </li>
                );
              })}
            </ul>
          )}
        </main>
      </div>
    </div>
  );
}
