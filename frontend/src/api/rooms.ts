/** A room: its upload, its scan, the manual editor, the room view. */
import { call, json, put } from "./client";
import type {
  AddSurfaceParams,
  ComposeAnswer,
  ComposeLayer,
  Kind,
  LoopParams,
  Preset,
  Pt,
  RenderParams,
  Room,
  Scan,
  Segmentation,
} from "./types";

export const rooms = {
  createRoom: (form: FormData) => call<Room>("/api/rooms", { method: "POST", body: form }),
  /** A room with its current scan (reopened from its link). */
  getRoom: (roomId: string) => call<Room>(`/api/rooms/${roomId}`),
  /** How many rooms are ahead of the upload that carries this ticket (null: not in the line). */
  queuePlace: (ticket: string) => call<{ ahead: number | null }>(`/api/scan-queue/${ticket}`),
  /** The rooms to start from: the caller's own presets, then the ones the admin shares. */
  listPresets: () => call<Preset[]>("/api/presets"),
  /** Start from a preset: a room of the caller's own, copied from it, as an upload answers. */
  openPreset: (presetId: string) => call<Room>(`/api/presets/${presetId}/open`, { method: "POST" }),
  /** Keep the caller's own room as a preset under this name (again: rename it). */
  savePreset: (roomId: string, name: string) => call<Preset>(`/api/rooms/${roomId}/preset`, json({ name })),
  removePreset: (roomId: string) => call<{ ok: boolean }>(`/api/rooms/${roomId}/preset`, { method: "DELETE" }),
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
};
