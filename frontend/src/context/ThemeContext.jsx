import { createContext, useContext, useEffect, useLayoutEffect, useState } from "react";

const ThemeContext = createContext(null);
const storageKey = "incite_theme";
const darkPreference = "(prefers-color-scheme: dark)";

function readPreference() {
  try {
    const saved = localStorage.getItem(storageKey);
    return saved === "light" || saved === "dark" ? saved : "system";
  } catch {
    return "system";
  }
}

export function ThemeProvider({ children }) {
  const [preference, setPreference] = useState(readPreference);
  const [systemDark, setSystemDark] = useState(() => window.matchMedia(darkPreference).matches);
  const theme = preference === "system" ? (systemDark ? "dark" : "light") : preference;

  useLayoutEffect(() => {
    const system = window.matchMedia(darkPreference);
    const update = () => setSystemDark(system.matches);
    update();
    system.addEventListener("change", update);
    return () => system.removeEventListener("change", update);
  }, []);

  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    try {
      localStorage.setItem(storageKey, preference);
    } catch {
      // The current theme still works when storage is unavailable.
    }
  }, [preference]);

  return (
    <ThemeContext.Provider value={{ preference, setPreference, theme }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme() {
  return useContext(ThemeContext);
}
