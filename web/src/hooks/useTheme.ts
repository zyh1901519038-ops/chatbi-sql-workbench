import { useCallback, useEffect, useState } from "react";

export type ThemeMode = "dark" | "light";

export function useTheme(initial: ThemeMode = "dark") {
  const [theme, setTheme] = useState<ThemeMode>(initial);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }, []);

  return { theme, setTheme, toggleTheme };
}
