import { useAuth } from "../auth";
import type { Page } from "../lib/shell";

/** The bar at the top: the customer page, the seller's console, the admin's, and
 *  the way in and out. */
export function TopBar({ page, user }: { page: Page; user: { email: string; role: string } | null }) {
  const { logout } = useAuth();
  const signOut = async () => {
    try {
      await logout();
    } finally {
      window.location.hash = ""; // back to the customer page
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
      ) : (
        <a className="shop-link" href="#login" title="Sign in" aria-label="Sign in">
          Sign in
        </a>
      )}
      {user && (
        <button className="topbar-signout" type="button" onClick={() => void signOut()}>
          Sign out
        </button>
      )}
    </header>
  );
}
