import { useRef } from "react";
import { useTheme } from "../context/ThemeContext";
import { Button, IconButton } from "./ui";

function ThemeIcon({ dark }) {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {dark ? (
        <path d="M20 15.2A8.4 8.4 0 0 1 8.8 4a8.5 8.5 0 1 0 11.2 11.2Z" />
      ) : (
        <>
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2m0 16v2m10-10h-2M4 12H2m17-7-1.4 1.4M6.4 17.6 5 19m14 0-1.4-1.4M6.4 6.4 5 5" />
        </>
      )}
    </svg>
  );
}

export default function ThemeControl() {
  const { preference, theme, setPreference } = useTheme();
  const details = useRef(null);
  const toggle = useRef(null);
  const nextTheme = theme === "dark" ? "light" : "dark";

  function dismiss(restoreFocus) {
    details.current.open = false;
    if (restoreFocus) toggle.current.focus();
  }

  return (
    <div className="shell-theme-control" role="group" aria-label="Appearance">
      <IconButton label={`Switch to ${nextTheme} theme`} onClick={() => {
        dismiss(false);
        setPreference(nextTheme);
      }}>
        <ThemeIcon dark={nextTheme === "dark"} />
      </IconButton>
      <details ref={details} className="shell-theme-options"
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) dismiss(false);
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape" && details.current.open) {
            event.preventDefault();
            dismiss(true);
          }
        }}>
        <summary ref={toggle} className="ui-button ui-icon-button" aria-label="Theme options" title="Theme options">
          <span className="shell-theme-chevron" aria-hidden="true" />
        </summary>
        <div className="shell-theme-popover">
          <Button aria-pressed={preference === "system"} onClick={() => {
            setPreference("system");
            dismiss(true);
          }}>Follow system</Button>
        </div>
      </details>
    </div>
  );
}
