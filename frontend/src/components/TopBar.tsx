import { useRef } from "react";

import { useAuth } from "../auth";
import { useHideOnScroll } from "../hooks/useHideOnScroll";
import type { Page } from "../lib/shell";
import { AccountMenu } from "./AccountMenu";
import { BrandLogo } from "./BrandLogo";
import { ExternalIcon } from "./icons";
import { ThemeToggle } from "./ThemeToggle";

interface Who {
  email: string;
  role: string;
  display_name?: string;
  shop_name?: string;
}

/** The bar at the top, frosted glass that goes away when the page is scrolled down and
 *  returns when it is scrolled up: the logo (the way to the first screen), the company's
 *  name, the ways between the room view, the seller's console and the admin's page, *Open
 *  Digital Showroom* (the seller's page, `#seller`; on that page *Go to Visualizer* instead), the light / dark button, and the
 *  account's sandwich menu on every page (the profile, the password, the way out). Signed out it is the name alone: the page under it is the
 *  sign-in page. */
export function TopBar({ page, user, onHome }: { page: Page; user: Who | null; onHome?: () => void }) {
  const { logout } = useAuth();
  const bar = useRef<HTMLElement>(null);
  const hidden = useHideOnScroll(bar);
  const signOut = async () => {
    try {
      await logout();
    } finally {
      window.location.hash = ""; // the next person starts at the start
    }
  };
  // the company, else the person's name, else (an account with neither) the email
  const company = user ? user.shop_name || user.display_name || user.email : "";
  const guest = user?.role === "guest"; // a phone that scanned the QR: the seller's tiles, not their account
  return (
    <header ref={bar} className={"topbar" + (hidden ? " is-hidden" : "")}>
      <a className="topbar-logo" href="#" aria-label="MarmorView home" onClick={() => onHome?.()}>
        <BrandLogo mark />
      </a>
      {user && <span className="brand">{company}</span>}
      {page === "admin" ? (
        <>
          <span className="hint">Admin</span>
          <a href="#demo-rooms">Demo rooms</a>
          <a href="#seller">Seller page</a>
        </>
      ) : user ? (
        <>
          {user.role === "admin" && <a href="#admin">Admin</a>}
          {user.role === "admin" && page !== "demo-rooms" && <a href="#demo-rooms">Demo rooms</a>}
        </>
      ) : null}
      {!user && <ThemeToggle />}
      {user && (
        <div className="topbar-actions">
          <ThemeToggle />
          {guest ? null : page === "seller" ? (
            <a className="topbar-showroom" href="#" onClick={() => onHome?.()}>
              Go to Visualizer <ExternalIcon />
            </a>
          ) : (
            <a className="topbar-showroom" href="#seller">
              Open Digital Showroom
            </a>
          )}
          {!guest && <AccountMenu onSignOut={signOut} />}
        </div>
      )}
    </header>
  );
}
