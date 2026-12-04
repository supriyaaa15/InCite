import { useEffect, useLayoutEffect, useState } from "react";

const STORAGE_KEY = "incite_workspace_panel_widths";
const CENTER_MIN = 500;
const LIMITS = {
  navigation: { min: 220, max: 390, initial: 272 },
  sources: { min: 240, max: 430, initial: 300 },
};

function clamp(value, min, max) {
  return Math.round(Math.min(max, Math.max(min, value)));
}

function readWidths() {
  let stored;
  try {
    stored = JSON.parse(localStorage.getItem(STORAGE_KEY));
  } catch {
    // Continue with defaults when local storage is blocked or invalid.
  }
  return Object.fromEntries(Object.entries(LIMITS).map(([side, { min, max, initial }]) => [
    side, Number.isFinite(stored?.[side]) ? clamp(stored[side], min, max) : initial,
  ]));
}

export default function useWorkspacePanels(workspace, { navigationOpen, sourcesOpen }) {
  const [preferred, setPreferred] = useState(readWidths);
  const [width, setWidth] = useState(() => document.documentElement.clientWidth);
  const [dragging, setDragging] = useState(null);

  useLayoutEffect(() => {
    const element = workspace.current;
    const measure = () => setWidth(element.clientWidth);
    const observer = new ResizeObserver(measure);
    measure();
    observer.observe(element);
    return () => observer.disconnect();
  }, [workspace]);

  useEffect(() => {
    if (dragging) return;
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(preferred));
    } catch {
      // Panel resizing still works without persistence.
    }
  }, [preferred, dragging]);

  const budget = Math.max(0, width - CENTER_MIN);
  let navigation = navigationOpen ? preferred.navigation : 0;
  let sources = sourcesOpen ? preferred.sources : 0;
  if (navigation + sources > budget && navigation && sources) {
    const flexibleNavigation = navigation - LIMITS.navigation.min;
    const flexibleSources = sources - LIMITS.sources.min;
    const excess = navigation + sources - budget;
    const flexibility = flexibleNavigation + flexibleSources;
    if (flexibility > 0) {
      navigation -= Math.ceil(excess * flexibleNavigation / flexibility);
      sources -= Math.floor(excess * flexibleSources / flexibility);
    }
  }
  navigation = navigationOpen ? Math.max(LIMITS.navigation.min, Math.min(navigation, budget)) : 0;
  sources = sourcesOpen ? Math.max(LIMITS.sources.min, Math.min(sources, budget)) : 0;

  function handleProps(side) {
    const width = side === "navigation" ? navigation : sources;
    const otherWidth = side === "navigation" ? sources : navigation;
    const otherSide = side === "navigation" ? "sources" : "navigation";
    const { min, max: absoluteMax } = LIMITS[side];
    const max = Math.max(min, Math.min(absoluteMax, budget - otherWidth));
    return {
      width, min, max, dragging: dragging === side,
      onDragChange: setDragging,
      onResize(next) {
        const adjusted = clamp(next, min, max);
        if (width === adjusted) return;
        setPreferred((current) => ({
          ...current,
          [otherSide]: otherWidth || current[otherSide],
          [side]: adjusted,
        }));
      },
    };
  }

  return { navigation, sources, dragging, handleProps };
}
