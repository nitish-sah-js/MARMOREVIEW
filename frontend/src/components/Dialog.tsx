import { type ReactNode, useEffect, useId, useRef } from "react";

import { CloseIcon } from "./icons";

interface Props {
  title: string;
  /** a class of its own, for what the dialog holds */
  className?: string;
  onClose: () => void;
  children: ReactNode;
}

/** A dialog over the blurred page, closed by its cross, Esc or a press outside it; the focus goes
 *  back to where it was. */
export function Dialog({ title, className, onClose, children }: Props) {
  const id = useId();
  const closeRef = useRef<HTMLButtonElement>(null);
  const close = useRef(onClose);
  close.current = onClose;

  useEffect(() => {
    const before = document.activeElement;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close.current();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (before instanceof HTMLElement) before.focus();
    };
  }, []);

  return (
    <div className="dialog-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={"dialog" + (className ? ` ${className}` : "")} role="dialog" aria-modal="true" aria-labelledby={id}>
        <header className="dialog-head">
          <h2 id={id}>{title}</h2>
          <button ref={closeRef} type="button" className="dialog-close" aria-label="Close" onClick={onClose}>
            <CloseIcon />
          </button>
        </header>
        <div className="dialog-body">{children}</div>
      </div>
    </div>
  );
}
