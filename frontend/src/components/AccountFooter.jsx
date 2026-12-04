import { useAuth } from "../context/AuthContext";
import { IconButton } from "./ui";

export default function AccountFooter() {
  const { user, logout } = useAuth();
  const identity = user?.email || "Account";
  const initials = Array.from(identity.split("@")[0].matchAll(/[\p{L}\p{N}]/gu), (match) => match[0])
    .slice(0, 2).join("").toUpperCase() || "A";

  return (
    <div className="account-footer">
      <span className="account-avatar" aria-hidden="true">{initials}</span>
      <span className="account-identity" title={identity}>{identity}</span>
      <IconButton label="Log out" onClick={logout}>
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
          strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
          <path d="M10 17v3H4V4h6v3m-1 5h11m-4-4 4 4-4 4" />
        </svg>
      </IconButton>
    </div>
  );
}
