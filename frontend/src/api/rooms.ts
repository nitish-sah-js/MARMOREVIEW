/** A room: its upload, its scan, the manual editor, the room view. */
import { call, json, put } from "./client";
import type {
  AddSurfaceParams,
  ComposeAnswer,
  ComposeLayer,
  Kind,
  LoopParams,
  Marble,
  OpenedShare,
  Pt,
  RenderParams,
  Room,
  Scan,
  Segmentation,
  ShareMade,
} from "./types";

export const rooms = {
  createRoom: (form: FormData) => call<Room>("/api/rooms", { method: "POST", body: form }),
  /** A room with its current scan (reopened from its link). */
  getRoom: (roomId: string) => call<Room>(`/api/rooms/${roomId}`),
  addSurface: (roomId: string, p: AddSurfaceParams) =>
    call<Scan>(`/api/rooms/${roomId}/scan/surfaces`, json(p)),
  /** Take a surface out of the scan (a clad object's faces and a countertop's go with it). */
  removeSurface: (roomId: string, surfaceId: string) =>
    call<Scan>(`/api/rooms/${roomId}/scan/surfaces/${encodeURIComponent(surfaceId)}`, { method: "DELETE" }),
  saveSplits: (roomId: string, surfaceId: string, lines: [number, number, number, number][], parts: Record<string, string | null>) =>
    call<Scan>(`/api/rooms/${roomId}/scan/surfaces/${encodeURIComponent(surfaceId)}/splits`, put({ lines, parts })),
  /** `skirting` is sent only when given: the server's own default (on) stands for a caller that says nothing. */
  compose: (roomId: string, layers: ComposeLayer[], skirting?: boolean) =>
    call<ComposeAnswer>(`/api/rooms/${roomId}/compose`, json(skirting === undefined ? { layers } : { layers, skirting })),
  segment: (roomId: string, points: Pt[], labels: number[], surface: Kind) =>
    call<Segmentation>(`/api/rooms/${roomId}/segment`, json({ points, labels, surface })),
  /** A rough loop; the model draws the exact outline inside it. */
  segmentLoop: (roomId: string, p: LoopParams) => call<Segmentation>(`/api/rooms/${roomId}/segment/loop`, json(p)),
  /** The Edge tool: the selection's edge along a straight line [x1, y1, x2, y2] made straight. */
  segmentEdge: (roomId: string, p: { line: [number, number, number, number]; base_mask_id: string; surface: Kind }) =>
    call<Segmentation>(`/api/rooms/${roomId}/segment/edge`, json(p)),
  /** A scanned surface as an editable selection (the start of "Fix a surface"). */
  surfaceSelection: (roomId: string, surfaceId: string) =>
    call<Segmentation>(`/api/rooms/${roomId}/scan/surfaces/${encodeURIComponent(surfaceId)}/selection`, json({})),
  render: (p: RenderParams) =>
    call<{ image_url: string; quad_height_mm: number }>("/api/render", json(p)),

  // ---- a room shown to a customer (the token travels in a cookie the server sets on open)
  /** Share this room with the products laid on it (a signed-in seller or the admin). */
  createShare: (roomId: string, marbleIds: string[]) =>
    call<ShareMade>(`/api/rooms/${roomId}/shares`, json({ marble_ids: marbleIds })),
  /** Open a share link: this browser keeps its token; a token nobody issued is a 404. */
  openShare: (token: string) => call<OpenedShare>("/api/shares/open", json({ token })),
  /** The products the shares this browser holds show on this room ([]: none). */
  sharedProducts: (roomId: string) => call<Marble[]>(`/api/rooms/${roomId}/shared`),
};
