import type { ReactNode, SelectHTMLAttributes } from "react";

interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  label?: string;
  tone?: "light" | "dark";
  children: ReactNode;
}

/**
 * Accessible select control matching Input styling.
 */
export function Select({ label, tone = "light", id, className = "", children, ...props }: SelectProps) {
  const toneClass =
    tone === "dark"
      ? "border-gold-500/25 bg-navy-950 text-ivory focus:border-gold-500"
      : "border-line bg-white text-ink focus:border-gold-500";

  return (
    <div className="space-y-1.5">
      {label && (
        <label
          htmlFor={id}
          className={`block text-xs font-medium ${tone === "dark" ? "text-gold-300" : "text-muted"}`}
        >
          {label}
        </label>
      )}
      <select
        id={id}
        className={`w-full rounded-xl border px-3.5 py-2 text-sm transition duration-150 focus:outline-none ${toneClass} ${className}`}
        {...props}
      >
        {children}
      </select>
    </div>
  );
}
