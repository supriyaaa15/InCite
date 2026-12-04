import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import ThemeControl from "../components/ThemeControl";
import { ErrorState, IconButton } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { fullNameError, newPasswordError } from "../utils/accountValidation";
import "../styles/auth.css";

function AuthBrand() {
  return (
    <aside className="auth-brand-panel" aria-label="About InCite">
      <div className="auth-wordmark">
        <span className="book-mark" aria-hidden="true" />
        <span className="shell-wordmark">InCite</span>
      </div>
      <div className="auth-brand-content">
        <p className="auth-headline">Your documents. <span>Deeper understanding.</span></p>
        <p className="auth-description">
          Bring your PDFs together, explore their ideas,
          and see the passages used to answer your questions.
        </p>
        <ul className="auth-capabilities">
          <li>Build a library of PDF collections</li>
          <li>Ask questions and compare documents</li>
          <li>Explore source excerpts and page references</li>
        </ul>
      </div>
    </aside>
  );
}

export default function LoginPage() {
  const [mode, setMode] = useState("login");
  const [showPassword, setShowPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState({});
  const [error, setError] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const inFlight = useRef(false);
  const heading = useRef(null);
  const { login, register } = useAuth();
  const navigate = useNavigate();
  const { state } = useLocation();
  const isSignup = mode === "register";
  const headingText = isSignup ? "Create your account." : "Welcome back.";
  const submitText = isSignup ? "Create account" : "Log in";
  const submittingText = isSignup ? "Creating account…" : "Logging in…";

  useEffect(() => {
    document.title = isSignup ? "Sign up · InCite" : "Log in · InCite";
  }, [isSignup]);

  function clearError(event) {
    const { name } = event.currentTarget;
    setFieldErrors((previous) => previous[name] ? { ...previous, [name]: undefined } : previous);
    setError(null);
  }

  function switchMode() {
    if (inFlight.current) return;
    setMode(isSignup ? "login" : "register");
    setShowPassword(false);
    setFieldErrors({});
    setError(null);
    heading.current.focus();
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (inFlight.current) return;

    const form = event.currentTarget;
    const data = new FormData(form);
    const email = data.get("email").trim();
    const password = data.get("password");
    const fullName = isSignup ? data.get("full_name").trim() : "";
    const errors = {};
    if (isSignup && fullNameError(fullName)) errors.full_name = fullNameError(fullName);
    if (!email) errors.email = "Enter your email address.";
    else if (form.elements.email.validity.typeMismatch) errors.email = "Enter a valid email address.";

    if (!password) errors.password = "Enter your password.";
    else if (isSignup && newPasswordError(password)) errors.password = newPasswordError(password);

    setFieldErrors(errors);
    setError(null);
    const firstInvalid = Object.keys(errors)[0];
    if (firstInvalid) {
      form.elements[firstInvalid].focus();
      return;
    }

    inFlight.current = true;
    setSubmitting(true);
    try {
      if (isSignup) await register(email, password, fullName);
      else await login(email, password);
      navigate("/", { replace: true });
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-experience">
      <AuthBrand />
      <section className="auth-form-panel" aria-labelledby="auth-heading">
        <div className="auth-appearance"><ThemeControl /></div>
        <div className="auth-form-content">
          <header className="auth-form-header">
            <h1 id="auth-heading" ref={heading} tabIndex={-1}>{headingText}</h1>
            <p>{isSignup ? "Start building your library." : "Log in to your workspace."}</p>
          </header>

          {error && <ErrorState>{error}</ErrorState>}
          {!isSignup && state?.passwordUpdated && (
            <p className="library-feedback" role="status">Password updated. Log in with your new password.</p>
          )}
          <form className="auth-form" onSubmit={handleSubmit} noValidate aria-busy={submitting}>
            {isSignup && (
              <div className="auth-field">
                <label htmlFor="full_name">Full name</label>
                <input
                  id="full_name" name="full_name" autoComplete="name"
                  required readOnly={submitting} onChange={clearError}
                  aria-invalid={fieldErrors.full_name ? true : undefined}
                  aria-describedby={fieldErrors.full_name ? "full-name-error" : undefined}
                />
                {fieldErrors.full_name && (
                  <p id="full-name-error" className="auth-field-error" role="alert">{fieldErrors.full_name}</p>
                )}
              </div>
            )}
            <div className="auth-field">
              <label htmlFor="email">Email address</label>
              <input
                id="email"
                name="email"
                type="email"
                inputMode="email"
                autoComplete={isSignup ? "email" : "username"}
                autoCapitalize="none"
                spellCheck={false}
                required
                readOnly={submitting}
                aria-invalid={fieldErrors.email ? true : undefined}
                aria-describedby={fieldErrors.email ? "email-error" : undefined}
                onChange={clearError}
              />
              {fieldErrors.email && <p id="email-error" className="auth-field-error" role="alert">{fieldErrors.email}</p>}
            </div>

            <div className="auth-field" key={mode}>
              <label htmlFor="password">Password</label>
              <div className="auth-password-field">
                <input
                  id="password"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete={isSignup ? "new-password" : "current-password"}
                  autoCapitalize="none"
                  spellCheck={false}
                  required
                  minLength={isSignup ? 8 : undefined}
                  readOnly={submitting}
                  aria-invalid={fieldErrors.password ? true : undefined}
                  aria-describedby={fieldErrors.password ? "password-error" : isSignup ? "password-hint" : undefined}
                  onChange={clearError}
                />
                <IconButton
                  aria-controls="password"
                  label={showPassword ? "Hide password" : "Show password"}
                  onClick={() => setShowPassword((visible) => !visible)}
                >
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                    strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                    {showPassword ? (
                      <path d="m3 3 18 18M10.6 10.6a2 2 0 0 0 2.8 2.8M9 5.5A10.6 10.6 0 0 1 12 5c5.5 0 9.5 7 9.5 7a14.5 14.5 0 0 1-2.6 3.2M6.1 7.1A17 17 0 0 0 2.5 12s4 7 9.5 7a9.5 9.5 0 0 0 4.1-1" />
                    ) : (
                      <>
                        <path d="M2.5 12s4-7 9.5-7 9.5 7 9.5 7-4 7-9.5 7-9.5-7-9.5-7Z" />
                        <circle cx="12" cy="12" r="2.5" />
                      </>
                    )}
                  </svg>
                </IconButton>
              </div>
              {fieldErrors.password ? (
                <p id="password-error" className="auth-field-error" role="alert">{fieldErrors.password}</p>
              ) : isSignup && <p id="password-hint" className="auth-field-hint">At least 8 characters.</p>}
            </div>

            <button className="btn-primary auth-submit" type="submit" disabled={submitting}>
              {submitting ? submittingText : submitText}
            </button>
          </form>
          <span className="auth-announcement" role="status">{submitting ? submittingText : ""}</span>

          <p className="auth-mode-switch">
            {isSignup ? "Already have an account?" : "New to InCite?"}{" "}
            <button className="btn-link" type="button" onClick={switchMode} disabled={submitting}>
              {isSignup ? "Log in" : "Sign up"}
            </button>
          </p>
        </div>
      </section>
    </main>
  );
}
