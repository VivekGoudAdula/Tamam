import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  Bell,
  BellRing,
  CheckCircle2,
  Clock,
  Coffee,
  Eye,
  EyeOff,
  LogOut,
  Play,
  Power,
  RotateCcw,
  ShieldAlert,
  WifiOff,
} from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { Badge, Button, Card, EmptyState, Input, Modal, Skeleton, Toast } from "../components/ui";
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

interface AvailabilityInfo {
  availability: "off_shift" | "available" | "busy" | "on_break";
  shift_toggle: "started" | "on_break" | "ended" | null;
  active_tasks: number;
  capacity: number;
  on_shift_scheduled: boolean;
}

interface StaffNotification {
  id: string;
  kind: "new_task" | "reminder" | "escalation";
  title: string;
  body: string;
  task_id: string;
  read: boolean;
  created_at: string;
}

interface PendingUndoAction {
  taskId: string;
  action: "acknowledge" | "complete";
  previousStatus: TaskItem["status"];
  note?: string;
  secondsLeft: number;
  timerId: number;
}

const AVAILABILITY_META: Record<
  AvailabilityInfo["availability"],
  { label: string; tone: "success" | "warning" | "danger" | "neutral" }
> = {
  available: { label: "Available", tone: "success" },
  busy: { label: "Busy (at capacity)", tone: "danger" },
  on_break: { label: "On break", tone: "warning" },
  off_shift: { label: "Off shift", tone: "neutral" },
};

function playChimeAndVibrate() {
  try {
    if ("vibrate" in navigator) {
      navigator.vibrate([180, 80, 180]);
    }
  } catch {
    // Ignore vibration errors on unsupported devices.
  }
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(784, ctx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(1046.5, ctx.currentTime + 0.14);
    gain.gain.setValueAtTime(0.08, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.32);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.34);
  } catch {
    // Ignore autoplay-blocked audio context.
  }
}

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
 * Mobile-first Staff PWA workspace with push/audio/vibration alerts and 5-second undo updates.
 */
export function StaffPage() {
  const { user, logout, changePassword } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const focusedTaskId = searchParams.get("task");

  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [availability, setAvailability] = useState<AvailabilityInfo | null>(null);
  const [togglingShift, setTogglingShift] = useState(false);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [hideEnglish, setHideEnglish] = useState(false);
  const [loadingInitial, setLoadingInitial] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [staffTab, setStaffTab] = useState<"tasks" | "history">("tasks");
  const [isOffline, setIsOffline] = useState(() =>
    typeof navigator !== "undefined" ? !navigator.onLine : false,
  );
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [newPass, setNewPass] = useState("");
  const [confirmPass, setConfirmPass] = useState("");
  const [passError, setPassError] = useState<string | null>(null);
  const [savingPass, setSavingPass] = useState(false);

  const [pendingUndo, setPendingUndo] = useState<PendingUndoAction | null>(null);
  const [latestAlert, setLatestAlert] = useState<StaffNotification | null>(null);
  const [notifPerm, setNotifPerm] = useState<NotificationPermission>(() =>
    typeof Notification !== "undefined" ? Notification.permission : "denied",
  );
  const seenNotifIds = useRef<Set<string>>(new Set());
  const initialNotifLoad = useRef(true);
  const swRegRef = useRef<ServiceWorkerRegistration | null>(null);

  const loadTasks = useCallback(async () => {
    try {
      const data = await apiRequest<TaskItem[]>("/tasks");
      setTasks(data);
      try {
        localStorage.setItem("tamam_staff_tasks_cache", JSON.stringify(data));
      } catch {
        // Ignore storage quota errors.
      }
    } catch {
      try {
        const cached = localStorage.getItem("tamam_staff_tasks_cache");
        if (cached) setTasks(JSON.parse(cached) as TaskItem[]);
      } catch {
        // Ignore cache parse errors.
      }
    }
  }, []);

  useEffect(() => {
    const onOnline = () => setIsOffline(false);
    const onOffline = () => setIsOffline(true);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, []);

  const loadAvailability = useCallback(async () => {
    try {
      const data = await apiRequest<AvailabilityInfo>("/staff/availability");
      setAvailability(data);
    } catch {
      // Ignore if profile missing.
    }
  }, []);

  const loadNotifications = useCallback(async () => {
    try {
      const items = await apiRequest<StaffNotification[]>("/staff/notifications");
      if (initialNotifLoad.current) {
        items.forEach((n) => seenNotifIds.current.add(n.id));
        initialNotifLoad.current = false;
        return;
      }
      const fresh = items.filter((n) => !n.read && !seenNotifIds.current.has(n.id));
      if (fresh.length > 0) {
        fresh.forEach((n) => seenNotifIds.current.add(n.id));
        const newest = fresh[0];
        setLatestAlert(newest);
        playChimeAndVibrate();
        if (typeof Notification !== "undefined" && Notification.permission === "granted") {
          const opts = {
            body: newest.body,
            icon: "/icon.svg",
            tag: `tamam-task-${newest.task_id}`,
            data: { taskId: newest.task_id },
          };
          if (swRegRef.current) {
            void swRegRef.current.showNotification(newest.title, opts);
          } else {
            const n = new Notification(newest.title, opts);
            n.onclick = () => {
              window.focus();
              setSearchParams({ task: newest.task_id });
            };
          }
        }
        void loadTasks();
      }
    } catch {
      // Ignore polling errors.
    }
  }, [loadTasks, setSearchParams]);

  useEffect(() => {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker
        .register("/sw.js")
        .then((reg) => {
          swRegRef.current = reg;
        })
        .catch(() => {
          // Ignore SW registration failures.
        });
    }
  }, []);

  useEffect(() => {
    let active = true;
    void Promise.all([loadTasks(), loadAvailability(), loadNotifications()]).finally(() => {
      if (active) {
        setLoadingInitial(false);
      }
    });

    const pollTimer = window.setInterval(() => {
      void loadTasks();
      void loadAvailability();
      void loadNotifications();
    }, 3000);
    const clockTimer = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1000);

    return () => {
      active = false;
      window.clearInterval(pollTimer);
      window.clearInterval(clockTimer);
    };
  }, [loadTasks, loadAvailability, loadNotifications]);

  useEffect(() => {
    if (!focusedTaskId || loadingInitial) return;
    const el = document.getElementById(`staff-task-${focusedTaskId}`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [focusedTaskId, loadingInitial, tasks.length]);

  useEffect(() => {
    if (!pendingUndo) return;
    const id = window.setInterval(() => {
      setPendingUndo((prev) =>
        prev && prev.secondsLeft > 1 ? { ...prev, secondsLeft: prev.secondsLeft - 1 } : prev,
      );
    }, 1000);
    return () => window.clearInterval(id);
  }, [pendingUndo?.taskId, pendingUndo?.action]);

  async function handleEnableAlerts() {
    if (typeof Notification === "undefined") return;
    const perm = await Notification.requestPermission();
    setNotifPerm(perm);
    if (perm === "granted" && swRegRef.current && "pushManager" in swRegRef.current) {
      try {
        const sub = await swRegRef.current.pushManager.getSubscription();
        if (sub) {
          await apiRequest("/staff/push-subscribe", {
            method: "POST",
            body: JSON.stringify(sub.toJSON()),
          });
        }
      } catch {
        // PushManager subscription optional without VAPID key.
      }
    }
  }

  const sortedTasks = useMemo(() => {
    const active = tasks.filter((t) => t.status !== "completed" && t.status !== "cancelled");
    return [...active].sort((a, b) => {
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

  const todayHistory = useMemo(() => {
    const todayStr = new Date().toDateString();
    return tasks.filter((t) => {
      if (t.status !== "completed" && t.status !== "cancelled") return false;
      const dt = new Date(t.completed_at || t.created_at);
      return dt.toDateString() === todayStr;
    });
  }, [tasks]);

  async function commitAction(
    taskId: string,
    action: "acknowledge" | "complete",
    note?: string,
  ) {
    try {
      await apiRequest<TaskItem>(`/tasks/${taskId}/${action}`, {
        method: "POST",
        body: JSON.stringify({ note }),
      });
      await loadTasks();
      await loadAvailability();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Action failed");
      await loadTasks();
    }
  }

  async function handleShiftAction(action: "start_shift" | "break" | "end_shift") {
    setTogglingShift(true);
    setError(null);
    try {
      const next = await apiRequest<AvailabilityInfo>("/staff/availability", {
        method: "POST",
        body: JSON.stringify({ action }),
      });
      setAvailability(next);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update availability");
    } finally {
      setTogglingShift(false);
    }
  }

  function handleAction(task: TaskItem, action: "acknowledge" | "complete") {
    setError(null);
    if (pendingUndo) {
      window.clearTimeout(pendingUndo.timerId);
      void commitAction(pendingUndo.taskId, pendingUndo.action, pendingUndo.note);
      setPendingUndo(null);
    }

    const previousStatus = task.status;
    const optimisticStatus: TaskItem["status"] =
      action === "acknowledge" ? "acknowledged" : "completed";
    const note = action === "complete" ? notes[task.id]?.trim() || undefined : undefined;

    setTasks((prev) =>
      prev.map((item) => (item.id === task.id ? { ...item, status: optimisticStatus } : item)),
    );

    const timerId = window.setTimeout(() => {
      setPendingUndo(null);
      void commitAction(task.id, action, note);
    }, 5000);

    setPendingUndo({
      taskId: task.id,
      action,
      previousStatus,
      note,
      secondsLeft: 5,
      timerId,
    });
  }

  function handleUndo() {
    if (!pendingUndo) return;
    window.clearTimeout(pendingUndo.timerId);
    const { taskId, previousStatus } = pendingUndo;
    setTasks((prev) =>
      prev.map((item) => (item.id === taskId ? { ...item, status: previousStatus } : item)),
    );
    setPendingUndo(null);
  }

  async function handleForcedPasswordChange(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPassError(null);
    if (newPass.length < 8) {
      setPassError("Password must be at least 8 characters.");
      return;
    }
    if (newPass !== confirmPass) {
      setPassError("Passwords do not match.");
      return;
    }
    setSavingPass(true);
    try {
      await changePassword(null, newPass);
      setNewPass("");
      setConfirmPass("");
    } catch (err) {
      setPassError(err instanceof ApiError ? err.message : "Failed to update password");
    } finally {
      setSavingPass(false);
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
                  {user?.hotel_name ?? "Tamam Hotel"}
                </span>
                <p className="mt-0.5 truncate text-xs text-ivory/80">
                  {user?.name ?? "Staff"} ·{" "}
                  <span className="capitalize">
                    {user?.department ? user.department.replace("_", " ") : "Staff"}
                  </span>
                </p>
              </div>
            </div>

            <div className="flex items-center gap-1.5">
              {typeof Notification !== "undefined" && notifPerm !== "granted" && (
                <button
                  type="button"
                  onClick={() => void handleEnableAlerts()}
                  aria-label="Enable push alerts"
                  className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1 rounded-xl border border-gold-500/40 bg-navy-900 px-2.5 text-xs font-medium text-gold-300 transition hover:bg-navy-800"
                >
                  <Bell className="h-4 w-4" />
                  <span>Alerts</span>
                </button>
              )}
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

          {availability && (
            <div className="mt-2.5 space-y-2 rounded-xl border border-gold-500/25 bg-navy-900/80 p-2.5">
              <div className="flex items-center justify-between gap-2 text-xs">
                <Badge tone={AVAILABILITY_META[availability.availability].tone}>
                  {AVAILABILITY_META[availability.availability].label}
                </Badge>
                <span className="font-mono tabular-nums text-ivory/80">
                  Load: {availability.active_tasks} / {availability.capacity}
                </span>
              </div>
              <div className="grid grid-cols-3 gap-1.5">
                <button
                  type="button"
                  disabled={togglingShift}
                  onClick={() => void handleShiftAction("start_shift")}
                  className={`flex min-h-[44px] items-center justify-center gap-1 rounded-lg px-2 text-[11px] font-semibold transition ${
                    availability.availability === "available" ||
                    availability.availability === "busy"
                      ? "bg-success text-white"
                      : "border border-gold-500/30 bg-navy-950 text-ivory hover:bg-navy-800"
                  }`}
                >
                  <Play className="h-3 w-3" />
                  <span>Start shift</span>
                </button>
                <button
                  type="button"
                  disabled={togglingShift}
                  onClick={() => void handleShiftAction("break")}
                  className={`flex min-h-[44px] items-center justify-center gap-1 rounded-lg px-2 text-[11px] font-semibold transition ${
                    availability.availability === "on_break"
                      ? "bg-warning text-white"
                      : "border border-gold-500/30 bg-navy-950 text-ivory hover:bg-navy-800"
                  }`}
                >
                  <Coffee className="h-3 w-3" />
                  <span>Break</span>
                </button>
                <button
                  type="button"
                  disabled={togglingShift}
                  onClick={() => void handleShiftAction("end_shift")}
                  className={`flex min-h-[44px] items-center justify-center gap-1 rounded-lg px-2 text-[11px] font-semibold transition ${
                    availability.availability === "off_shift"
                      ? "bg-navy-800 text-gold-300 ring-1 ring-gold-500/50"
                      : "border border-gold-500/30 bg-navy-950 text-ivory hover:bg-navy-800"
                  }`}
                >
                  <Power className="h-3 w-3" />
                  <span>End shift</span>
                </button>
              </div>
            </div>
          )}
        </header>

        <Modal
          open={Boolean(user?.must_change_password)}
          onClose={() => {}}
          title="Change temporary password"
          subtitle="You must set a personal password before starting your shift."
        >
          <form onSubmit={(e) => void handleForcedPasswordChange(e)} className="space-y-4">
            <Input
              id="forced_new_password"
              label="New password"
              tone="dark"
              type="password"
              required
              minLength={8}
              value={newPass}
              onChange={(e) => setNewPass(e.target.value)}
            />
            <Input
              id="forced_confirm_password"
              label="Confirm password"
              tone="dark"
              type="password"
              required
              minLength={8}
              value={confirmPass}
              onChange={(e) => setConfirmPass(e.target.value)}
            />
            {passError && <Toast tone="danger" message={passError} />}
            <Button type="submit" disabled={savingPass} className="w-full">
              {savingPass ? "Updating..." : "Save password"}
            </Button>
          </form>
        </Modal>

        {/* Main Content */}
        <main className="flex-1 space-y-3.5 px-4 py-4 pb-[calc(5rem+env(safe-area-inset-bottom))]">
          {latestAlert && (
            <button
              type="button"
              onClick={() => {
                setSearchParams({ task: latestAlert.task_id });
                void apiRequest(`/staff/notifications/${latestAlert.id}/read`, { method: "POST" });
                setLatestAlert(null);
              }}
              className="flex w-full items-start justify-between gap-2 rounded-xl border border-gold-500/50 bg-navy-900 px-3.5 py-2.5 text-left text-xs text-ivory shadow-royal"
            >
              <div>
                <div className="font-semibold text-gold-300">{latestAlert.title}</div>
                <div className="mt-0.5 text-ivory/90">{latestAlert.body}</div>
              </div>
              <span className="shrink-0 text-[11px] font-semibold text-gold-300 underline">
                Open
              </span>
            </button>
          )}

          {error && <Toast tone="danger" message={error} />}

          {isOffline && (
            <div className="flex items-center justify-between gap-2 rounded-xl border border-warning/40 bg-warning/15 px-3 py-2 text-xs text-ink">
              <span className="flex items-center gap-1.5 font-medium">
                <WifiOff className="h-4 w-4 text-warning" />
                Offline — showing cached tasks.
              </span>
              <button
                type="button"
                onClick={() => {
                  void loadTasks();
                  void loadAvailability();
                }}
                className="min-h-[36px] rounded-lg border border-warning/40 px-2.5 font-semibold"
              >
                Retry
              </button>
            </div>
          )}

          <div className="grid grid-cols-2 gap-1.5 rounded-xl bg-navy-900 p-1">
            <button
              type="button"
              onClick={() => setStaffTab("tasks")}
              className={`min-h-[44px] rounded-lg text-xs font-semibold transition ${
                staffTab === "tasks"
                  ? "bg-gold-500 text-navy-950 shadow-sm"
                  : "text-ivory/80 hover:text-ivory"
              }`}
            >
              My tasks ({sortedTasks.length})
            </button>
            <button
              type="button"
              onClick={() => setStaffTab("history")}
              className={`min-h-[44px] rounded-lg text-xs font-semibold transition ${
                staffTab === "history"
                  ? "bg-gold-500 text-navy-950 shadow-sm"
                  : "text-ivory/80 hover:text-ivory"
              }`}
            >
              Today&apos;s history ({todayHistory.length})
            </button>
          </div>

          {loadingInitial ? (
            <div className="space-y-3">
              <Skeleton className="h-44 w-full rounded-2xl" />
              <Skeleton className="h-44 w-full rounded-2xl" />
              <Skeleton className="h-36 w-full rounded-2xl" />
            </div>
          ) : (staffTab === "tasks" ? sortedTasks : todayHistory).length === 0 ? (
            <EmptyState
              title={staffTab === "tasks" ? "No tasks assigned" : "No completed tasks today"}
              description={
                staffTab === "tasks"
                  ? "You are all caught up. New guest or manager assignments will appear here automatically."
                  : "Completed or cancelled tasks from today will appear here."
              }
            />
          ) : (
            <ul className="space-y-3.5">
              {(staffTab === "tasks" ? sortedTasks : todayHistory).map((task) => {
                const overdue = isTaskOverdue(task);
                const sla = formatSlaCountdown(task.ack_due_at, task.status, nowMs);
                const feasibilityText = formatFeasibility(task.feasibility);
                const isFocused = focusedTaskId === task.id;

                return (
                  <li key={task.id} id={`staff-task-${task.id}`} className="animate-slide-in">
                    <Card
                      className={`border-line bg-white p-4 ${PRIORITY_STRIPE[task.priority]} ${
                        isFocused ? "ring-2 ring-gold-500" : ""
                      }`}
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
                          {task.sla_flagged && <Badge tone="danger">SLA flagged</Badge>}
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
                              className="max-w-[70ch] whitespace-pre-line text-lg font-semibold leading-relaxed text-ink"
                            >
                              {task.instruction.local}
                            </p>

                            {!hideEnglish && task.instruction.language !== "en" && (
                              <p className="max-w-[70ch] whitespace-pre-line border-t border-line pt-2 text-sm leading-relaxed text-muted">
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
                          Due{" "}
                          {new Date(task.ack_due_at).toLocaleTimeString([], {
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

                      {/* Big One-Tap Actions with Instant Update + 5s Undo */}
                      {task.status === "assigned" && (
                        <div className="mt-3.5">
                          <button
                            type="button"
                            onClick={() => handleAction(task, "acknowledge")}
                            className="inline-flex min-h-[52px] w-full items-center justify-center gap-2 rounded-xl bg-navy-900 px-4 py-3 text-base font-semibold text-gold-300 shadow-sm transition hover:bg-navy-800"
                          >
                            <CheckCircle2 className="h-5 w-5" />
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
                            onClick={() => handleAction(task, "complete")}
                            className="inline-flex min-h-[52px] w-full items-center justify-center gap-2 rounded-xl bg-success px-4 py-3 text-base font-semibold text-white shadow-sm transition hover:opacity-95"
                          >
                            <CheckCircle2 className="h-5 w-5" />
                            <span>Done</span>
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

        {/* Sticky 5-second Undo Bar */}
        {pendingUndo && (
          <div className="sticky bottom-0 z-30 border-t border-gold-500/40 bg-navy-950 px-4 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] text-ivory shadow-royal-lg">
            <div className="flex items-center justify-between gap-3">
              <span className="text-xs font-medium">
                Marked{" "}
                <strong className="text-gold-300">
                  {pendingUndo.action === "acknowledge" ? "acknowledged" : "done"}
                </strong>{" "}
                · saving in {pendingUndo.secondsLeft}s
              </span>
              <button
                type="button"
                onClick={handleUndo}
                className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl bg-gold-500 px-4 text-xs font-bold text-navy-950 transition hover:bg-gold-300"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                <span>Undo</span>
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
