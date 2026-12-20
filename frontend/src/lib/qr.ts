import qrcode from "qrcode-generator";

/** The quiet margin a scanner needs around a QR, in its squares. */
const MARGIN = 4;

/** A text as a QR: the side of its box and its dark squares as one SVG path. Drawn here, so
 *  no outside service is told what it says. */
export function qrPath(text: string): { side: number; d: string } {
  const qr = qrcode(0, "M"); // 0: the smallest that holds the text
  qr.addData(text);
  qr.make();
  const n = qr.getModuleCount();
  let d = "";
  for (let y = 0; y < n; y++) {
    for (let x = 0; x < n; x++) if (qr.isDark(y, x)) d += `M${x + MARGIN} ${y + MARGIN}h1v1h-1z`;
  }
  return { side: n + 2 * MARGIN, d };
}
