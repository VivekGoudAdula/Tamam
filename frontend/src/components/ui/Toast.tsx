import { CheckCircle2, AlertTriangle } from "lucide-react";

interface ToastProps {
  tone?: "success" | "danger" | "warning";
  message: string;
}

/**
 * Inline notification banner/toast.
 */
export function Toast({ tone = "success", message }: ToastProps) {
  const styles =
    tone === "danger"
      ? "border-danger/30 bg-danger/10 text-danger"
      : tone === "warning"
        ? "border-warning/30 bg-warning/10 text-warning"
        : "border-success/30 bg-success/10 text-success";

  return (
    <div className={`flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs font-medium ${styles}`}>
      {tone === "success" ? (
        <CheckCircle2 className="h-4 w-4 shrink-0" />
      ) : (
        <AlertTriangle className="h-4 w-4 shrink-0" />
      )}
      <span>{message}</span>
    </div>
  );
}
