import { useState } from "react";
import { useAuth } from "../auth";
import { useProfile } from "../hooks/useProfile";
import { ErrorNote } from "./ErrorNote";

/** The signed-in seller's own profile: the name, the shop's name, the password
 *  and the way out. */
export function ProfilePanel({ onSignOut }: { onSignOut?: () => void | Promise<void> } = {}) {
  const { user, logout } = useAuth();
  const profile = useProfile();
  const { busy, message, error } = profile;
  const [name, setName] = useState(user?.display_name ?? "");
  const [shop, setShop] = useState(user?.shop_name ?? "");
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");

  if (!user) return null;

  async function saveProfile(e: React.FormEvent) {
    e.preventDefault();
    await profile.saveProfile(name, shop);
  }

  async function savePassword(e: React.FormEvent) {
    e.preventDefault();
    if (await profile.savePassword(current, next)) {
      setCurrent("");
      setNext("");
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
      <ErrorNote message={error} />
      <button className="ghost small" type="button" onClick={() => void (onSignOut ? onSignOut() : logout())}>
        Sign out
      </button>
    </form>
  );
}
