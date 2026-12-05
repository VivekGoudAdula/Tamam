import type { InputHTMLAttributes } from "react";

interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  tone?: "light" | "dark";
}

/**
 * Accessible form input with 12px radius and 1px hairline border.
 */
export function Input({ label, tone = "light", id, className = "", ...props }: InputProps) {
  const toneClass =
    tone === "dark"
      ? "border-gold-500/25 bg-navy-950 text-ivory placeholder-slate-500 focus:border-gold-500"
      : "border-line bg-white text-ink placeholder-muted/60 focus:border-gold-500";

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
      <input
        id={id}
        className={`w-full rounded-xl border px-3.5 py-2.5 text-sm transition duration-150 focus:outline-none ${toneClass} ${className}`}
        {...props}
      />
    </div>
  );
}
