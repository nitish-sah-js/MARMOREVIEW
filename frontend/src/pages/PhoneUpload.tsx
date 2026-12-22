import { useEffect } from "react";

import type { Room } from "../api";
import { BrandLogo } from "../components/BrandLogo";
import { TilesIcon } from "../components/icons";
import { PhotoInput } from "../components/PhotoInput";
import { usePhoneSend } from "../hooks/usePhoneSend";

interface Props {
  code: string;
  /** On to the seller's tiles on this phone: in this room, or on the first screen. */
  onVisualize: (room: Room | null) => void;
}

/** What the QR opens on the phone (`#phone=<code>`): one photo, sent to the computer that shows
 *  the QR, and the way to the seller's tiles on the phone itself. Once the photo is scanned its
 *  room opens here by itself, as it does on the computer. No account. */
export function PhoneUpload({ code, onVisualize }: Props) {
  const { state, error, send, visit, room, slow } = usePhoneSend(code);
  const arrived = state === "sent" ? room : null;
  useEffect(() => {
    if (arrived) onVisualize(arrived);
  }, [arrived]); // eslint-disable-line react-hooks/exhaustive-deps
  const visualize = (label: string, inRoom: Room | null, first = false) =>
    visit && (
      <button type="button" className={"phone-button" + (first ? "" : " second")} onClick={() => onVisualize(inRoom)}>
        <TilesIcon />
        {label}
      </button>
    );

  return (
    <main className="phone-page">
      <BrandLogo />
      <div className="phone-card">
        {state === "checking" && <p role="status">Connecting to your computer…</p>}
        {state === "ready" && (
          <>
            <h1>Photo of the room</h1>
            <p>It opens on your computer by itself{visit ? ", and here" : ""}.</p>
            {error && (
              <p className="phone-error" role="alert">
                {error}
              </p>
            )}
            <label className="phone-button">
              <PhotoInput hidden capture="environment" onFile={(f) => void send(f)} />
              Take a photo
            </label>
            <label className="phone-button second">
              <PhotoInput hidden onFile={(f) => void send(f)} />
              Choose a photo
            </label>
            {visualize("Visualize tiles on this phone", null)}
          </>
        )}
        {state === "sending" && (
          <div role="status">
            <h1>Sending…</h1>
            <p>Keep this page open.</p>
          </div>
        )}
        {state === "sent" && (
          <>
            <div role="status">
              <h1>Photo sent</h1>
              {visit ? (
                <p>
                  <span className="spinner" /> Your room is being prepared. It opens here by itself.
                </p>
              ) : (
                <p>Continue on your computer. You can close this page.</p>
              )}
              {visit && slow && <p>This takes longer than usual. Keep the page on your computer open.</p>}
            </div>
            {slow && visualize("See the tiles meanwhile", null)}
          </>
        )}
        {state === "ended" && (
          <>
            <div role="alert">
              <h1>{room ? "Your room is ready" : "This code has ended"}</h1>
              <p>{room ? "To send another photo, scan the QR on your computer again." : "Scan the QR on your computer again."}</p>
            </div>
            {room && visualize("Continue with your room", room, true)}
            {visualize("Back to the tiles", null)}
          </>
        )}
      </div>
    </main>
  );
}
