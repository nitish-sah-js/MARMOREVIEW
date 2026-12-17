import { useAuth } from "../auth";
import type { Page } from "../lib/shell";

/** The bar at the top: the ways between the room view, the seller's console and the
 *  admin's page, and the way out. Signed out it is the name alone: the page under it is
 *  the sign-in page. */
export function TopBar({ page, user }: { page: Page; user: { email: string; role: string } | null }) {
  const { logout } = useAuth();
  const signOut = async () => {
    try {
      await logout();
    } finally {
      window.location.hash = ""; // the next person starts at the start
    }
  };
  return (
    <header className="topbar">
      <span className="brand">Marble Visualizer</span>
      {page === "seller" ? (
        <>
          <span className="hint">Your catalogue</span>
          <a href="#">Customer view</a>
        </>
      ) : page === "admin" ? (
        <>
          <span className="hint">Admin</span>
          <a href="#seller">Seller page</a>
        </>
      ) : user ? (
        <>
          <span className="hint">{user.email}</span>
          <a href="#seller">Your catalogue</a>
          {user.role === "admin" && <a href="#admin">Admin</a>}
        </>
      ) : null}
      {user && (
        <button className="topbar-signout" type="button" onClick={() => void signOut()}>
          Sign out
        </button>
      )}
    </header>
  );
}
