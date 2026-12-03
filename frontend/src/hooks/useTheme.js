import { useEffect, useState } from "react";

const STORAGE_KEY = "va_theme_mode";

export function useTheme() {
  const [theme, setTheme] = useState(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      return saved === "night" ? "night" : "day";
    } catch {
      return "day";
    }
  });

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // Ignore storage failures in restricted browsing contexts
    }
  }, [theme]);

  const toggleTheme = () => setTheme((prev) => (prev === "day" ? "night" : "day"));

  return { theme, toggleTheme };
}
