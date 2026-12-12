import { useState } from "react";
import { ApiError } from "../api";
import { useAuth } from "../auth";
import { ErrorNote } from "../components/ErrorNote";

/** A finger, not a mouse: focusing a field there opens the keyboard over half the page
 *  before the visitor has read it, so nothing is focused on load. */
function touchScreen(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches;
}

/** Signing in and signing up. A seller account is active at once; the admin can
 *  deactivate it later. */
export function Login({ onDone }: { onDone: () => void }) {
  const { login, signup } = useAuth();
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [shop, setShop] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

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

  return (
    <form className="panel login" onSubmit={submit}>
      <h2>{mode === "login" ? "Sign in" : "Create a seller account"}</h2>
      <p className="hint">
        {mode === "login"
          ? "Your account holds your catalogue and your own tile library."
          : "Your uploads and the changes you make to them are kept as training material for our model."}
      </p>
      {mode === "signup" && (
        <>
          <label>
            Your name
            <input value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" />
          </label>
          <label>
            Shop name
            <input value={shop} onChange={(e) => setShop(e.target.value)} autoComplete="organization" />
          </label>
        </>
      )}
      <label>
        Email
        <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" autoFocus={!touchScreen()} />
      </label>
      <label>
        Password
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete={mode === "login" ? "current-password" : "new-password"}
        />
      </label>
      {mode === "signup" && <p className="hint">At least 10 characters.</p>}
      <ErrorNote message={error} />
      <div className="row actions">
        <button className="primary" disabled={busy || !email.trim() || !password}>
          {busy ? "…" : mode === "login" ? "Sign in" : "Create the account"}
        </button>
        <button
          type="button"
          className="ghost"
          onClick={() => {
            setMode(mode === "login" ? "signup" : "login");
            setError(null);
          }}
        >
          {mode === "login" ? "Create an account" : "I have an account"}
        </button>
      </div>
    </form>
  );
}
