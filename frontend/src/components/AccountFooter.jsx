import { useEffect, useId, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import AccountSettings from "./AccountSettings";
import "../styles/account.css";

const actions = [
  { id: "profile", label: "Edit profile", icon: "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z" },
  { id: "security", label: "Change password", icon: "M7 11V7a5 5 0 0 1 10 0v4M5 11h14v10H5z" },
  { id: "logout", label: "Log out", icon: "M10 17v3H4V4h6v3m-1 5h11m-4-4 4 4-4 4" },
];

export default function AccountFooter() {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const [settingsTab, setSettingsTab] = useState(null);
  const footer = useRef(null);
  const trigger = useRef(null);
  const menu = useRef(null);
  const menuId = useId();
  const identity = user?.full_name || user?.email || "Account";
  const nameParts = user?.full_name?.split(/\s+/u) || [];
  const initialsSource = nameParts.length > 1
    ? [nameParts[0], nameParts.at(-1)].map((part) => Array.from(part).find((char) => /[\p{L}\p{N}]/u.test(char)) || "").join("")
    : identity.split("@")[0];
  const initials = Array.from(initialsSource.matchAll(/[\p{L}\p{N}]/gu), ([char]) => char)
    .slice(0, 2).join("").toUpperCase() || "A";

  useEffect(() => {
    if (!open) return;
    const closeOutside = (event) => {
      if (!footer.current.contains(event.target)) setOpen(false);
    };
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, [open]);

  function handleKeys(event) {
    if (event.key === "Escape" && open) {
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
      trigger.current.focus();
    }
  }

  function choose(id) {
    setOpen(false);
    trigger.current.focus();
    if (id === "logout") logout();
    else setSettingsTab(id);
  }

  return (
    <>
      <div
        className="account-footer" ref={footer} onKeyDown={handleKeys}
        onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false); }}
      >
        <button
          type="button" className="account-trigger" ref={trigger}
          aria-label={`Account settings for ${identity}`} title={identity}
          aria-expanded={open} aria-controls={menuId}
          onClick={() => setOpen((value) => !value)}
          onKeyDown={(event) => {
            if (event.key !== "ArrowDown") return;
            event.preventDefault();
            setOpen(true);
            requestAnimationFrame(() => menu.current?.querySelector("button")?.focus());
          }}
        >
          <span className="account-avatar" aria-hidden="true">{initials}</span>
          <span className="account-identity">{identity}</span>
          <svg className="account-chevron" width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
            <path d="m4 10 4-4 4 4" fill="none" stroke="currentColor" strokeWidth="1.5" />
          </svg>
        </button>
        <div className="account-actions" id={menuId} ref={menu} hidden={!open}>
          {actions.map(({ id, label, icon }) => (
            <button key={id} type="button" onClick={() => choose(id)}>
              <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d={icon} />
              </svg>
              {label}
            </button>
          ))}
        </div>
      </div>
      {settingsTab && (
        <AccountSettings initialTab={settingsTab} initials={initials} onClose={() => {
          setSettingsTab(null);
          trigger.current?.focus();
        }} />
      )}
    </>
  );
}
