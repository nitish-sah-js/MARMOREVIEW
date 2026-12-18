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

/** The country codes offered with the phone number (the first is the default). */
const DIAL_CODES = [
  { code: "+91", name: "India" },
  { code: "+977", name: "Nepal" },
  { code: "+92", name: "Pakistan" },
  { code: "+880", name: "Bangladesh" },
  { code: "+94", name: "Sri Lanka" },
  { code: "+971", name: "United Arab Emirates" },
  { code: "+966", name: "Saudi Arabia" },
  { code: "+974", name: "Qatar" },
  { code: "+965", name: "Kuwait" },
  { code: "+1", name: "United States / Canada" },
  { code: "+44", name: "United Kingdom" },
  { code: "+61", name: "Australia" },
  { code: "+65", name: "Singapore" },
  { code: "+49", name: "Germany" },
];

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
  const [dial, setDial] = useState(DIAL_CODES[0].code);
  const [phone, setPhone] = useState("");
  const [whatsapp, setWhatsapp] = useState(false);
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
      else {
        // the phone is optional: sent as "+" and the digits, with its country code
        const number = phone ? dial + phone : "";
        await signup({
          email: email.trim(), password, display_name: name.trim(), shop_name: shop.trim(),
          ...(number ? { phone: number, phone_is_whatsapp: whatsapp } : {}),
        });
      }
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
              <div className="auth-pair">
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
              </div>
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
          {signingUp && (
            <div className="auth-field auth-phone-field">
              <label htmlFor="auth-phone">Phone (With Country Code)</label>
              <div className="auth-phone">
                <select aria-label="Country code" value={dial} onChange={(e) => setDial(e.target.value)}>
                  {DIAL_CODES.map((c) => (
                    <option key={c.name} value={c.code} title={c.name}>
                      {c.code}
                    </option>
                  ))}
                </select>
                <input
                  id="auth-phone"
                  type="tel"
                  inputMode="numeric"
                  autoComplete="tel-national"
                  placeholder="Enter Your Phone Number"
                  value={phone}
                  // digits only, and no leading zero: the country code stands in for it
                  onChange={(e) => setPhone(e.target.value.replace(/\D/g, "").replace(/^0+/, ""))}
                  pattern="[0-9]{6,14}"
                  title="6 to 14 digits, without the country code"
                />
              </div>
              <label className="auth-tick">
                <input type="checkbox" checked={whatsapp} onChange={(e) => setWhatsapp(e.target.checked)} />
                Is this your whatsapp no.?
              </label>
            </div>
          )}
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
