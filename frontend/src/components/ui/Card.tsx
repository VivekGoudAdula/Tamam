import type { HTMLAttributes, ReactNode } from "react";

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  tone?: "light" | "dark";
  children: ReactNode;
}

/**
 * Surface card with 1px hairline border, 16px radius, and subtle shadow.
 */
export function Card({ tone = "light", className = "", children, ...props }: CardProps) {
  const toneClass =
    tone === "dark"
      ? "bg-navy-900 border-gold-500/20 text-ivory shadow-royal-lg"
      : "bg-white border-line text-ink shadow-royal";
  return (
    <div className={`rounded-2xl border p-6 ${toneClass} ${className}`} {...props}>
      {children}
    </div>
  );
}
