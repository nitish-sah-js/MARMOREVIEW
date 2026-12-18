import { useCallback, useRef, useState } from "react";

import { useDismiss } from "../hooks/useDismiss";
import { HamburgerIcon } from "./icons";
import { ProfilePanel } from "./ProfilePanel";

/** The sandwich button at the bar's right end: the account (the profile, the password, and the way out). */
export function AccountMenu({ onSignOut }: { onSignOut: () => void | Promise<void> }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setOpen(false), []);
  useDismiss(box, open, close);
  return (
    <div className="account-menu" ref={box}>
      <button type="button" className="theme-toggle account-btn" aria-label="Account menu" aria-expanded={open}
        aria-haspopup="true" onClick={() => setOpen((o) => !o)}>
        <HamburgerIcon />
      </button>
      {open && (
        <div className="account-pop" role="region" aria-label="Your account">
          <h2>Your account</h2>
          <ProfilePanel onSignOut={onSignOut} />
        </div>
      )}
    </div>
  );
}
