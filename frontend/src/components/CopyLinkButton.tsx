import { useEffect, useState } from "react";

/** Puts the address of the room on the clipboard: it holds the room and the tiles laid (the room is private to
 *  its owner and the admin, so the link opens it for them). */
export function CopyLinkButton() {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  useEffect(() => {
    if (state === "idle") return;
    const t = setTimeout(() => setState("idle"), 2500);
    return () => clearTimeout(t);
  }, [state]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setState("copied");
    } catch {
      setState("failed");
    }
  }

  return (
    <div className="copy-link">
      <button type="button" className="ghost small" onClick={() => void copy()}>
        Copy room link
      </button>
      <span className={"hint" + (state === "failed" ? " error" : "")} role="status">
        {state === "copied" && "Link copied"}
        {state === "failed" && "Couldn't copy: copy the address from the address bar."}
      </span>
    </div>
  );
}
