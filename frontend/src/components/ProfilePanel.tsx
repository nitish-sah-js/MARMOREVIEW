import { useState } from "react";
import { api, ApiError } from "../api";
import { useAuth } from "../auth";

/** The signed-in seller's own profile: the name, the shop's name, the password
 *  and the way out. */
export function ProfilePanel() {
  const { user, logout, refresh } = useAuth();
  const [name, setName] = useState(user?.display_name ?? "");
  const [shop, setShop] = useState(user?.shop_name ?? "");
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (!user) return null;

  async function saveProfile(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await api.updateProfile({ display_name: name, shop_name: shop });
      await refresh();
      setMessage("Saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : (err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function savePassword(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await api.changePassword({ current_password: current, new_password: next });
      setCurrent("");
      setNext("");
      setMessage("The password is changed. Your other sessions have been signed out.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : (err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="profile" onSubmit={saveProfile}>
      <p className="hint">
        Signed in as <strong>{user.email}</strong>
        {user.role === "admin" && " (admin)"}
      </p>
      <label>
        Your name
        <input value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" />
      </label>
      <label>
        Shop name
        <input value={shop} onChange={(e) => setShop(e.target.value)} autoComplete="organization" />
      </label>
      <button className="small" disabled={busy}>
        Save the profile
      </button>

      <hr />
      <span className="hint">Change the password</span>
      <label>
        Current password
        <input type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" />
      </label>
      <label>
        New password
        <input type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" />
      </label>
      <button className="small" type="button" disabled={busy || !current || !next} onClick={savePassword}>
        Change the password
      </button>

      {message && <p className="hint">{message}</p>}
      {error && <p className="error">{error}</p>}
      <button className="ghost small" type="button" onClick={() => void logout()}>
        Sign out
      </button>
    </form>
  );
}
