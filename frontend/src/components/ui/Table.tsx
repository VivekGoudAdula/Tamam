import type { ReactNode } from "react";

/**
 * Responsive hairline table container.
 */
export function Table({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <div className={`overflow-x-auto rounded-2xl border border-line bg-white shadow-royal ${className}`}>
      <table className="w-full border-collapse text-left text-xs text-ink">{children}</table>
    </div>
  );
}
