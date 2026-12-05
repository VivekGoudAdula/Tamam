import type { ReactNode } from "react";

interface EmptyStateProps {
  title: string;
  description?: string;
  action?: ReactNode;
}

/**
 * Calm empty state block with a small line-art hospitality ornament.
 */
export function EmptyState({ title, description, action }: EmptyStateProps) {
  return (
    <div className="rounded-2xl border border-dashed border-line bg-ivory/60 px-6 py-10 text-center">
      <svg
        aria-hidden="true"
        viewBox="0 0 64 48"
        className="mx-auto mb-3 h-10 w-14 text-gold-700"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M12 34h40" />
        <path d="M16 34a16 16 0 0 1 32 0" />
        <path d="M32 14v4" />
        <path d="M27 14h10" />
        <path d="M8 38h48" />
      </svg>
      <p className="text-sm font-semibold text-ink">{title}</p>
      {description && (
        <p className="mx-auto mt-1 max-w-[48ch] text-xs leading-relaxed text-muted">
          {description}
        </p>
      )}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
