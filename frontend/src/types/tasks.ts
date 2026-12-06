export type Department = "front_desk" | "housekeeping" | "engineering" | "fnb" | "security";
export type TaskPriority = "low" | "normal" | "high" | "urgent";
export type TaskStatus = "open" | "queued" | "assigned" | "acknowledged" | "completed" | "cancelled";

export interface TaskItem {
  id: string;
  title: string;
  description: string;
  department: Department;
  priority: TaskPriority;
  room: string | null;
  guest_id: string | null;
  status: TaskStatus;
  assigned_to: string | null;
  assigned_to_name: string | null;
  created_by: string;
  source: "manual" | "guest";
  created_at: string;
  ack_due_at: string;
  completed_at: string | null;
  note: string | null;
  note_en?: string | null;
  feasibility?: Record<string, unknown> | string | null;
  instruction?: {
    en: string;
    local: string;
    language: string;
    auto_translated: boolean;
    translation_unavailable?: boolean;
  } | null;
  reminders?: number;
  reassign_count?: number;
  escalated?: boolean;
  sla_flagged?: boolean;
  assignee_history?: { staff_id: string; staff_name: string; assigned_at: string }[];
  verification?: "none" | "pending" | "confirmed" | "unconfirmed" | "reopened";
  reopen_count?: number;
  reopened_by_guest?: boolean;
}

export function formatFeasibility(feasibility: TaskItem["feasibility"]): string | null {
  if (!feasibility) {
    return null;
  }
  if (typeof feasibility === "string") {
    return feasibility;
  }
  const parts: string[] = [];
  if (feasibility.check) {
    parts.push(String(feasibility.check));
  }
  if (feasibility.result) {
    parts.push(String(feasibility.result));
  }
  if (feasibility.flag) {
    parts.push(`[${String(feasibility.flag)}]`);
  }
  if (Array.isArray(feasibility.alternatives) && feasibility.alternatives.length > 0) {
    parts.push(`(${feasibility.alternatives.length} alternatives)`);
  }
  return parts.length > 0 ? parts.join(" · ") : JSON.stringify(feasibility);
}

export interface AuditEventItem {
  id: string;
  timestamp: string;
  actor: {
    id: string;
    role: string;
    type: "user" | "system" | "agent" | "simulated_staff";
  };
  action: string;
  task_id: string;
  status_before: string | null;
  status_after: string;
  note: string | null;
}

export function isTaskOverdue(task: TaskItem): boolean {
  if (task.status !== "open" && task.status !== "queued" && task.status !== "assigned") {
    return false;
  }
  return Date.now() > new Date(task.ack_due_at).getTime();
}
