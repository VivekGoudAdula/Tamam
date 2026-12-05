import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

export type AppTheme = "light" | "royal-dark";

interface ThemeContextValue {
  theme: AppTheme;
  toggleTheme: () => void;
}

const STORAGE_KEY = "tamam-theme";
const ThemeContext = createContext<ThemeContextValue | null>(null);

/**
 * Provides light / royal-dark theme state persisted per device in localStorage.
 */
export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<AppTheme>(() => {
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      return saved === "royal-dark" ? "royal-dark" : "light";
    } catch {
      return "light";
    }
  });

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      window.localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // Ignore storage errors in private mode.
    }
  }, [theme]);

  function toggleTheme() {
    setTheme((prev) => (prev === "light" ? "royal-dark" : "light"));
  }

  return (
    <ThemeContext.Provider value={{ theme, toggleTheme }}>
      {children}
    </ThemeContext.Provider>
  );
}

/**
 * Hook to read and toggle the current app theme.
 */
export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    throw new Error("useTheme must be used inside ThemeProvider");
  }
  return ctx;
}
