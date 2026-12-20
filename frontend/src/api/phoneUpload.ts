/** A room photo from the phone to the computer (the QR on the first screen). */
import { call, callBlob } from "./client";
import type { PhoneLink, PhoneState } from "./types";

export const phoneUpload = {
  /** The computer: a new code for the QR. */
  createPhoneLink: () => call<PhoneLink>("/api/phone-upload", { method: "POST" }),
  /** The computer: whether the phone has the page open, or the photo is there (404: the code ended). */
  phoneLinkState: (id: string) => call<{ state: PhoneState }>(`/api/phone-upload/${id}`),
  phoneLinkPhoto: (id: string) => callBlob(`/api/phone-upload/${id}/photo`),
  /** The computer: it has the photo, or left the page. */
  endPhoneLink: (id: string) => call<{ ok: boolean }>(`/api/phone-upload/${id}`, { method: "DELETE" }),
  /** The phone: the page is open (401: the code has ended). */
  phoneOpened: (code: string) =>
    call<{ ok: boolean }>("/api/phone-upload/opened", { method: "POST", headers: { "X-Phone-Code": code } }),
  /** The phone: the photo itself. */
  sendPhonePhoto: (code: string, photo: Blob) =>
    call<{ ok: boolean }>("/api/phone-upload/photo", { method: "POST", headers: { "X-Phone-Code": code }, body: photo }),
};
