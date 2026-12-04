import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { fullNameError, newPasswordError } from "../utils/accountValidation";
import { Button, ErrorState, IconButton } from "./ui";

const TABS = ["Profile", "Security"];

function PasswordField({ name, label, autoComplete, readOnly }) {
  const id = useId();
  const [show, setShow] = useState(false);
  return (
    <div className="library-dialog-field">
      <label htmlFor={id}>{label}</label>
      <div className="account-password-field">
        <input id={id} name={name} type={show ? "text" : "password"} autoComplete={autoComplete}
          autoCapitalize="none" spellCheck={false} readOnly={readOnly} required />
        <IconButton label={`${show ? "Hide" : "Show"} ${label.toLowerCase()}`}
          aria-controls={id} onClick={() => setShow((value) => !value)}>
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
            <path d="M2.5 12s4-7 9.5-7 9.5 7 9.5 7-4 7-9.5 7-9.5-7-9.5-7Z" />
            <circle cx="12" cy="12" r="2.5" />
            {show && <path d="m3 3 18 18" />}
          </svg>
        </IconButton>
      </div>
    </div>
  );
}

export default function AccountSettings({ initialTab, initials, onClose }) {
  const { user, updateProfile, changePassword } = useAuth();
  const navigate = useNavigate();
  const id = useId();
  const dialog = useRef(null);
  const tabs = useRef([]);
  const inFlight = useRef(false);
  const [active, setActive] = useState(initialTab === "security" ? 1 : 0);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const profile = active === 0;

  useEffect(() => {
    if (!dialog.current.open) dialog.current.showModal();
    dialog.current.querySelector('[aria-selected="true"]').focus();
  }, []);

  function selectTab(index) {
    if (inFlight.current || active === index) return;
    setActive(index);
    setError("");
    setSaved(false);
  }

  function moveTab(event) {
    const destinations = { ArrowLeft: 1 - active, ArrowRight: 1 - active, Home: 0, End: 1 };
    const next = destinations[event.key];
    if (typeof next !== "number") return;
    event.preventDefault();
    if (inFlight.current) return;
    selectTab(next);
    tabs.current[next].focus();
  }

  async function submit(event) {
    event.preventDefault();
    if (inFlight.current) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const fullName = profile ? data.get("full_name").trim() : "";
    const currentPassword = data.get("current_password");
    const newPassword = data.get("new_password");
    const confirmPassword = data.get("confirm_password");
    const validation = profile
      ? [["full_name", fullNameError(fullName)]]
      : [
        ["current_password", !currentPassword && "Enter your current password."],
        ["new_password", newPasswordError(newPassword) || (newPassword === currentPassword && "Choose a different password.")],
        ["confirm_password", newPassword !== confirmPassword && "The new passwords do not match."],
      ];
    const invalid = validation.find(([, message]) => message);
    setSaved(false);
    if (invalid) {
      setError(invalid[1]);
      form.elements[invalid[0]].focus();
      return;
    }

    inFlight.current = true;
    setPending(true);
    setError("");
    try {
      if (profile) {
        await updateProfile(fullName);
        form.elements.full_name.value = fullName;
        setSaved(true);
      } else {
        await changePassword({ currentPassword, newPassword, confirmPassword });
        navigate("/login", { replace: true, state: { passwordUpdated: true } });
      }
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return createPortal(
    <dialog
      ref={dialog} className="library-dialog account-settings"
      aria-labelledby={`${id}-title`} onClose={onClose}
      onCancel={(event) => { if (inFlight.current) event.preventDefault(); }}
    >
      <div className="account-settings-heading">
        <h2 id={`${id}-title`}>Account settings</h2>
        <IconButton label="Close account settings" disabled={pending} onClick={() => dialog.current.close()}>×</IconButton>
      </div>
      <div className="account-tabs" role="tablist" aria-label="Account settings" onKeyDown={moveTab}>
        {TABS.map((label, index) => (
          <button key={label} type="button" role="tab" ref={(node) => { tabs.current[index] = node; }}
            id={`${id}-tab-${index}`} aria-controls={`${id}-panel-${index}`} aria-selected={active === index}
            aria-disabled={pending || undefined} tabIndex={active === index ? 0 : -1}
            onClick={() => selectTab(index)}>{label}</button>
        ))}
      </div>
      {TABS.map((label, index) => (
        <div key={label} id={`${id}-panel-${index}`} role="tabpanel"
          aria-labelledby={`${id}-tab-${index}`} hidden={active !== index}>
          {active === index && (
            <form onSubmit={submit} onChange={() => { setSaved(false); setError(""); }}
              noValidate aria-busy={pending}>
              {profile ? (
                <>
                  <span className="account-avatar account-profile-avatar" aria-hidden="true">{initials}</span>
                  <div className="library-dialog-field">
                    <label htmlFor={`${id}-name`}>Full name</label>
                    <input id={`${id}-name`} name="full_name" autoComplete="name" required
                      defaultValue={user?.full_name || ""} readOnly={pending} />
                  </div>
                  <div className="library-dialog-field">
                    <label htmlFor={`${id}-email`}>Email address</label>
                    <input id={`${id}-email`} type="email" value={user?.email || ""} readOnly />
                  </div>
                </>
              ) : (
                <>
                  <input type="text" name="username" autoComplete="username" value={user?.email || ""} readOnly hidden />
                  <PasswordField name="current_password" label="Current password" autoComplete="current-password" readOnly={pending} />
                  <PasswordField name="new_password" label="New password" autoComplete="new-password" readOnly={pending} />
                  <PasswordField name="confirm_password" label="Confirm new password" autoComplete="new-password" readOnly={pending} />
                  <p className="account-settings-hint">Use at least 8 characters and at most 72 UTF-8 bytes. Changing your password signs you out on all devices.</p>
                </>
              )}
              {error && <ErrorState>{error}</ErrorState>}
              <p className="library-feedback account-feedback" role="status">{saved ? "Profile updated." : ""}</p>
              <div className="library-dialog-actions">
                <Button disabled={pending} onClick={() => dialog.current.close()}>{saved ? "Done" : "Cancel"}</Button>
                <Button type="submit" className="library-primary" disabled={pending}>
                  {profile ? (pending ? "Saving…" : "Save changes") : (pending ? "Updating…" : "Update password")}
                </Button>
              </div>
            </form>
          )}
        </div>
      ))}
    </dialog>,
    document.body,
  );
}
