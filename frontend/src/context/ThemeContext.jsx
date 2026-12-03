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

  useLayoutEffect(() => {
    const system = window.matchMedia(darkPreference);
    function applyTheme() {
      document.documentElement.dataset.theme =
        preference === "system" ? (system.matches ? "dark" : "light") : preference;
    }

    applyTheme();
    if (preference !== "system") return;
    system.addEventListener("change", applyTheme);
    return () => system.removeEventListener("change", applyTheme);
  }, [preference]);

  useEffect(() => {
    try {
      localStorage.setItem(storageKey, preference);
    } catch {
      // The current theme still works when storage is unavailable.
    }
  }, [preference]);

  return (
    <ThemeContext.Provider value={{ preference, setPreference }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme() {
  return useContext(ThemeContext);
}
