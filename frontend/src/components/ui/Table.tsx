import type { ReactNode } from "react";

/**
 * Responsive hairline table container.
 */
export function Table({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <div className={`overflow-x-auto rounded-xl border border-line bg-white ${className}`}>
      <table className="w-full border-collapse text-left text-xs text-ink">{children}</table>
    </div>
  );
}
