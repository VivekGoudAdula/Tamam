import { Moon, Sun } from "lucide-react";
import { useTheme } from "../../context/ThemeContext";

interface ThemeToggleProps {
  compact?: boolean;
  className?: string;
}

/**
 * Accessible toggle between Light and Royal Dark themes.
 */
export function ThemeToggle({ compact = false, className = "" }: ThemeToggleProps) {
  const { theme, toggleTheme } = useTheme();
  const isDark = theme === "royal-dark";

  return (
    <button
      type="button"
      onClick={toggleTheme}
      aria-label={isDark ? "Switch to light theme" : "Switch to royal dark theme"}
      title={isDark ? "Switch to light theme" : "Switch to royal dark theme"}
      className={`inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1.5 rounded-xl border px-3 text-xs font-medium transition ${className}`}
    >
      {isDark ? (
        <Sun className="h-4 w-4 text-gold-300" />
      ) : (
        <Moon className="h-4 w-4 text-gold-700" />
      )}
      {!compact && <span>{isDark ? "Light" : "Royal Dark"}</span>}
    </button>
  );
}
