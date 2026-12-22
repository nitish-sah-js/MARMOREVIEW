import { useMemo, useState } from "react";

import { usePhoneUpload } from "../hooks/usePhoneUpload";
import { qrPath } from "../lib/qr";
import { Dialog } from "./Dialog";
import { ZoomIcon } from "./icons";

interface Props {
  /** On screen: a code is kept only while it can be seen. */
  active: boolean;
  onPhoto: (file: File, visit?: string) => void;
}

function Qr({ text }: { text: string }) {
  const { side, d } = useMemo(() => qrPath(text), [text]);
  return (
    <svg className="qr" viewBox={`0 0 ${side} ${side}`} role="img" aria-label="QR code for your phone" shapeRendering="crispEdges">
      <path d={d} fill="#000" />
    </svg>
  );
}

/** The QR on the first screen: scanned with the phone, the photo taken there opens here, and the
 *  phone may lay the tiles itself. A click shows it large, over the blurred page. */
export function PhoneQr({ active, onPhoto }: Props) {
  const phone = usePhoneUpload(active, onPhoto);
  const [large, setLarge] = useState(false);

  let title = "On desktop? Scan QR to upload from phone";
  let text = "Your photo opens here instantly, and you can try the tiles on the phone too. No app needed.";
  if (phone.at === "ready" && phone.opened) {
    title = "Phone connected";
    text = "Take or choose a photo on your phone. It opens here by itself.";
  } else if (phone.at === "arrived") {
    title = "Photo received";
    text = "Opening your room…";
  } else if (phone.at === "no-address") {
    title = "Uploading from a phone is not set up here";
    text = "Open this page at its public address, or set MARBLE_PUBLIC_URL on the server.";
  } else if (phone.at === "failed") {
    title = "The phone upload is not available right now";
    text = "Trying again… You can upload a photo from this computer.";
  }

  return (
    <>
      <div className="home-qr">
        {phone.at === "ready" && (
          <button type="button" className="qr-open" aria-label="Show the QR large" title="Show the QR large" onClick={() => setLarge(true)}>
            <Qr text={phone.link} />
            <ZoomIcon />
          </button>
        )}
        {phone.at === "starting" && <div className="qr" aria-hidden="true" />}
        <div role="status">
          <b>{title}</b>
          <span>{text}</span>
        </div>
      </div>
      {large && phone.at === "ready" && (
        <Dialog title={phone.opened ? title : "Scan with your phone"} className="qr-dialog" onClose={() => setLarge(false)}>
          <Qr text={phone.link} />
          <p>{phone.opened ? text : "Open the phone's camera and point it at the code."}</p>
        </Dialog>
      )}
    </>
  );
}
