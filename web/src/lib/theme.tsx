import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

export type ThemeMode = "system" | "light" | "dark";

const THEME_STORAGE_KEY = "etf_theme_mode";

export const THEME_INIT_SCRIPT = `(function(){try{var m=localStorage.getItem("${THEME_STORAGE_KEY}");var mode=(m==="light"||m==="dark"||m==="system")?m:"system";var sys=window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches;var dark=mode==="system"?sys:mode==="dark";var el=document.documentElement;el.classList.toggle("dark",dark);el.setAttribute("data-theme",dark?"dark":"light");el.style.colorScheme=dark?"dark":"light";}catch(e){}})();`;

interface ThemeContextValue {
  themeMode: ThemeMode;
  isDark: boolean;
  setThemeMode: (mode: ThemeMode) => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

function readSavedThemeMode(): ThemeMode {
  if (typeof window === "undefined") return "system";
  const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
  return saved === "light" || saved === "dark" || saved === "system" ? saved : "system";
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  // Match prerendered shell on first render to avoid React 19 hydration mismatch;
  // THEME_INIT_SCRIPT in <head> already applies the real theme before first paint.
  const [themeMode, setThemeModeState] = useState<ThemeMode>("system");
  const [systemDark, setSystemDark] = useState<boolean>(true);
  const [hydrated, setHydrated] = useState<boolean>(false);

  const isDark = themeMode === "system" ? systemDark : themeMode === "dark";

  useEffect(() => {
    const saved = readSavedThemeMode();
    setThemeModeState(saved);
    if (window.matchMedia) {
      const mq = window.matchMedia("(prefers-color-scheme: dark)");
      setSystemDark(mq.matches);
      const onChange = (e: MediaQueryListEvent) => setSystemDark(e.matches);
      mq.addEventListener("change", onChange);
      setHydrated(true);
      return () => mq.removeEventListener("change", onChange);
    }
    setHydrated(true);
  }, []);

  useEffect(() => {
    if (!hydrated || typeof document === "undefined") return;
    const html = document.documentElement;
    html.classList.toggle("dark", isDark);
    html.setAttribute("data-theme", isDark ? "dark" : "light");
    html.style.colorScheme = isDark ? "dark" : "light";
    window.localStorage.setItem(THEME_STORAGE_KEY, themeMode);
  }, [hydrated, isDark, themeMode]);

  const setThemeMode = (mode: ThemeMode) => {
    setThemeModeState(mode);
    if (typeof window !== "undefined") {
      window.localStorage.setItem(THEME_STORAGE_KEY, mode);
    }
  };

  return (
    <ThemeContext.Provider value={{ themeMode, isDark, setThemeMode }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    throw new Error("useTheme must be used within ThemeProvider");
  }
  return ctx;
}
