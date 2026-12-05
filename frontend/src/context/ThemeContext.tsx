import { createContext, useContext, useEffect, type ReactNode } from "react";

export type AppTheme = "royal-dark";

interface ThemeContextValue {
  theme: AppTheme;
  toggleTheme: () => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

/**
 * Provides the Royal Dark theme across the application.
 */
export function ThemeProvider({ children }: { children: ReactNode }) {
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", "royal-dark");
  }, []);

  return (
    <ThemeContext.Provider value={{ theme: "royal-dark", toggleTheme: () => {} }}>
      {children}
    </ThemeContext.Provider>
  );
}

/**
 * Hook to read the current app theme.
 */
export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    throw new Error("useTheme must be used inside ThemeProvider");
  }
  return ctx;
}
