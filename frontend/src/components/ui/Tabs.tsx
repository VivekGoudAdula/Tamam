interface TabItem {
  key: string;
  label: string;
  badge?: number;
}

interface TabsProps {
  items: TabItem[];
  activeKey: string;
  onChange: (key: string) => void;
}

/**
 * Hairline tab switcher.
 */
export function Tabs({ items, activeKey, onChange }: TabsProps) {
  return (
    <nav className="flex flex-wrap gap-1 rounded-xl border border-line bg-sand p-1">
      {items.map((item) => {
        const active = item.key === activeKey;
        return (
          <button
            key={item.key}
            type="button"
            onClick={() => onChange(item.key)}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition duration-150 ${
              active ? "bg-navy-900 text-ivory shadow-sm" : "text-muted hover:text-ink"
            }`}
          >
            <span>{item.label}</span>
            {item.badge !== undefined && item.badge > 0 && (
              <span className="rounded-full bg-gold-500 px-1.5 py-0.5 text-[10px] font-semibold text-navy-950">
                {item.badge}
              </span>
            )}
          </button>
        );
      })}
    </nav>
  );
}
