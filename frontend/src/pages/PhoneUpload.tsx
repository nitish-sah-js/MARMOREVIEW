import { BrandLogo } from "../components/BrandLogo";
import { PhotoInput } from "../components/PhotoInput";
import { usePhoneSend } from "../hooks/usePhoneSend";

/** What the QR opens on the phone (`#phone=<code>`): one photo, sent to the computer that
 *  shows the QR. No account: the code can do only that. */
export function PhoneUpload({ code }: { code: string }) {
  const { state, error, send } = usePhoneSend(code);

  return (
    <main className="phone-page">
      <BrandLogo />
      <div className="phone-card">
        {state === "checking" && <p role="status">Connecting to your computer…</p>}
        {state === "ready" && (
          <>
            <h1>Photo of the room</h1>
            <p>It opens on your computer by itself.</p>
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
          </>
        )}
        {state === "sending" && (
          <div role="status">
            <h1>Sending…</h1>
            <p>Keep this page open.</p>
          </div>
        )}
        {state === "sent" && (
          <div role="status">
            <h1>Photo sent</h1>
            <p>Continue on your computer. You can close this page.</p>
          </div>
        )}
        {state === "ended" && (
          <div role="alert">
            <h1>This code has ended</h1>
            <p>Scan the QR on your computer again.</p>
          </div>
        )}
      </div>
    </main>
  );
}
