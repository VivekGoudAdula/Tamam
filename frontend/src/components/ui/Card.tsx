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
      ? "bg-navy-900/95 border-gold-500/25 text-ivory"
      : "bg-white border-line text-ink shadow-royal";
  return (
    <div className={`rounded-2xl border p-6 transition duration-200 ${toneClass} ${className}`} {...props}>
      {children}
    </div>
  );
}
