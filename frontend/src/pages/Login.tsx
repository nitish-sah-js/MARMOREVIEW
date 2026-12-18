import { useEffect, useState } from "react";
import { ApiError } from "../api";
import { useAuth } from "../auth";
import { BrandLogo } from "../components/BrandLogo";
import { ErrorNote } from "../components/ErrorNote";
import { useHash } from "../hooks/useHash";

/** A finger, not a mouse: focusing a field there opens the keyboard over half the page
 *  before the visitor has read it, so nothing is focused on load. */
function touchScreen(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches;
}

const POINTS = [
  "Apply tiles, stones, wallpapers & more on any room photo",
  "Get real-time, realistic previews",
  "Share with clients, architects & dealers",
];

function Check() {
  return (
    <svg className="auth-check" viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path d="M7.5 12.5l3 3 6-6.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function Eye({ off }: { off: boolean }) {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
      <path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
      <circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" strokeWidth="1.5" />
      {off && <path d="M4 4l16 16" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />}
    </svg>
  );
}

/** Signing in and signing up, on one screen: what the product is for on the left, the form
 *  on the right. A seller account is active at once; the admin can deactivate it later.
 *  `#signup` (the home page's Try For Free) opens the account form. */
export function Login({ onDone }: { onDone: () => void }) {
  const { login, signup } = useAuth();
  const hash = useHash();
  const [mode, setMode] = useState<"login" | "signup">(hash.startsWith("#signup") ? "signup" : "login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [name, setName] = useState("");
  const [shop, setShop] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // the address moved between the two (the browser's back button): so does the form
  useEffect(() => {
    if (hash.startsWith("#signup")) setMode("signup");
    else if (hash.startsWith("#login")) setMode("login");
  }, [hash]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") await login(email.trim(), password);
      else await signup({ email: email.trim(), password, display_name: name.trim(), shop_name: shop.trim() });
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : (err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const signingUp = mode === "signup";
  // the email and the password always; the name and the company's name to sign up
  const incomplete = !email.trim() || !password || (signingUp && (!name.trim() || !shop.trim()));

  return (
    <div className="auth-page">
      <div className="auth-shell">
        <section className="auth-info">
          <a className="auth-logo" href="#" aria-label="MarmorView home">
            <BrandLogo />
          </a>
          <p className="auth-kicker">MarmorView AI-Powered Room Visualizer</p>
          <h1>Showcase your products in real rooms instantly.</h1>
          <p className="auth-lead">
            Join the fastest-growing network of brands using AI to drive engagement, boost sales, and stand out from the
            competition.
          </p>
          <ul className="auth-points">
            {POINTS.map((text) => (
              <li key={text}>
                <Check />
                {text}
              </li>
            ))}
          </ul>
        </section>

        <form className="auth-card" onSubmit={submit}>
          <h2>{signingUp ? "Create a seller account" : "Login to continue"}</h2>
          <p className="auth-sub">
            {signingUp
              ? "Your uploads and the changes you make to them are kept as training material for our model."
              : "Enter your details to access your account."}
          </p>
          {signingUp && (
            <>
              <label>
                <span>
                  Your name <b aria-hidden="true">*</b>
                </span>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Enter your name"
                  autoComplete="name"
                  required
                />
              </label>
              <label>
                <span>
                  Company name <b aria-hidden="true">*</b>
                </span>
                <input
                  value={shop}
                  onChange={(e) => setShop(e.target.value)}
                  placeholder="Enter your company name"
                  autoComplete="organization"
                  required
                />
              </label>
            </>
          )}
          <label>
            <span>
              Email Address <b aria-hidden="true">*</b>
            </span>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="Enter your email"
              autoComplete="email"
              autoFocus={!touchScreen()}
            />
          </label>
          <div className="auth-field">
            <label htmlFor="auth-password">
              <span>
                Password <b aria-hidden="true">*</b>
              </span>
            </label>
            <div className="auth-password">
              <input
                id="auth-password"
                type={showPassword ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter your password"
                autoComplete={signingUp ? "new-password" : "current-password"}
              />
              <button
                type="button"
                className="auth-eye"
                aria-label={showPassword ? "Hide the password" : "Show the password"}
                onClick={() => setShowPassword((v) => !v)}
              >
                <Eye off={showPassword} />
              </button>
            </div>
          </div>
          {signingUp && <p className="auth-hint">At least 10 characters.</p>}
          <ErrorNote message={error} />
          <div className="auth-foot">
            <button className="auth-submit" disabled={busy || incomplete}>
              {busy ? "…" : signingUp ? "Create the account" : "Login"}
            </button>
            <p className="auth-switch">
              {signingUp ? "Already have an account? " : "Don't have an account? "}
              <button
                type="button"
                onClick={() => {
                  setMode(signingUp ? "login" : "signup");
                  setError(null);
                }}
              >
                {signingUp ? "Login" : "Create Account"}
              </button>
            </p>
          </div>
        </form>
      </div>
    </div>
  );
}
