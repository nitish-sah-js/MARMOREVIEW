/**
 * The app's own state: which page is shown, which tile is picked, which room is
 * open, whether the manual editor is.
 *
 * It was eight `useState`s in `App.tsx`, set together in five places; one of them set
 * out of step is how "the second room link still shows the first room" happened. Here
 * every way from one state to the next is one case of one pure function.
 */
import type { Kind, Marble, Room, Scan, ScanSurface } from "../api";
import type { StoredLayer } from "./restore";

/** The pages, by their hash: the room view's (the tiles to pick, then the room) has none. */
export type Page = "customer" | "seller" | "admin" | "demo-rooms" | "login";

interface Picked {
  product: Marble;
  kind: Kind;
}

/** "Fix a surface": the manual editor, opened from the room view. */
interface Fixing {
  room: Room;
  surface?: ScanSurface;
  kind: Kind;
}

/** What the editor hands back to the room view; `n` tells one hand-over from the next. */
export interface ScanPatch {
  roomId: string;
  scan: Scan;
  kind: Kind;
  n: number;
  /** the surface that was fixed; none when one was added */
  replaced?: string;
}

/**
 * A room reopened from its link. The room view keeps its room in its own state and
 * stays mounted, so a link to another room must start a new room view: `n` is its key.
 */
interface Restored {
  room: Room;
  layers: StoredLayer[];
  skirting: boolean;
  n: number;
}

export interface Shell {
  page: Page;
  /** The catalogue's tab. */
  catalogueKind: Kind;
  /** The latest pick. The room view stays mounted once there is one. */
  picked: Picked | null;
  /** The catalogue is shown (the room view, if there is one, is hidden behind it). */
  browsing: boolean;
  /** What "browsing" shows: the home page (`pages/Home.tsx`, the first screen) or the tiles. */
  home: boolean;
  /** A room photo to start the room view with; `n` tells one start from the next, and `visit`
   *  is the phone it came from (it gets the scanned room too). */
  start: { file: File; n: number; visit?: string } | null;
  fixing: Fixing | null;
  scanPatch: ScanPatch | null;
  restore: Restored | null;
}

export type ShellAction =
  | { type: "page"; page: Page }
  | { type: "catalogueKind"; kind: Kind }
  | { type: "pick"; product: Marble; kind: Kind }
  | { type: "browse" }
  /** Back to the first screen. */
  | { type: "home" }
  /** Back to the room that is open in the room view. */
  | { type: "room" }
  /** "Pick a tile" was said (a link could not be opened): the tiles are shown instead of the first
   *  screen; somebody already in a room is left in it. */
  | { type: "tiles" }
  /** A photo chosen on the home page: the room view starts with it, and with this tile. */
  | { type: "startRoom"; file: File; product: Marble; kind: Kind; visit?: string }
  | { type: "fix"; room: Room; surface?: ScanSurface; kind: Kind }
  | { type: "fixCancel" }
  | { type: "fixDone"; scan: Scan; roomId: string; kind: Kind; replaced?: string }
  | { type: "restore"; room: Room; layers: StoredLayer[]; skirting?: boolean; product: Marble; kind: Kind }
  | { type: "openTile"; product: Marble; kind: Kind }
  | { type: "roomDeleted"; id: string }
  /** Somebody else is signed in now (signed out, or in as another account). */
  | { type: "signedInChanged" };

/** The page an address names. A room link or a tile link is the room view's page. */
export function pageOf(hash: string): Page {
  if (hash.startsWith("#admin")) return "admin";
  if (hash.startsWith("#demo-rooms")) return "demo-rooms";
  if (hash.startsWith("#seller")) return "seller";
  if (hash.startsWith("#login") || hash.startsWith("#signup")) return "login";
  return "customer";
}

/** The bare address: a signed-out visitor gets the home page here. Any other address (a
 *  room link, a tile link, the seller's page) is the sign-in page, and is followed once
 *  they have signed in. */
export function isHome(hash: string): boolean {
  return hash === "" || hash === "#";
}

export function initialShell(hash: string): Shell {
  return {
    page: pageOf(hash),
    catalogueKind: "floor",
    picked: null,
    browsing: true,
    home: true,
    start: null,
    fixing: null,
    scanPatch: null,
    restore: null,
  };
}

export function shellReducer(state: Shell, action: ShellAction): Shell {
  switch (action.type) {
    case "page":
      return { ...state, page: action.page };
    case "catalogueKind":
      return { ...state, catalogueKind: action.kind };
    case "pick":
      // an editor open on the pick before belongs to that pick
      return { ...state, fixing: null, picked: { product: action.product, kind: action.kind }, browsing: false };
    case "browse":
      return { ...state, browsing: true, home: false };
    case "home":
      return { ...state, browsing: true, home: true };
    case "room":
      return state.picked ? { ...state, browsing: false } : state;
    case "tiles":
      return state.browsing && state.home ? { ...state, home: false } : state;
    case "startRoom":
      return {
        ...state,
        fixing: null,
        picked: { product: action.product, kind: action.kind },
        browsing: false,
        start: { file: action.file, n: (state.start?.n ?? 0) + 1, visit: action.visit },
      };
    case "fix":
      return { ...state, fixing: { room: action.room, surface: action.surface, kind: action.kind } };
    case "fixCancel":
      return { ...state, fixing: null };
    case "fixDone":
      // The room and the kind are the saving editor's own, carried by the action: the
      // save answers after an await, and by then the editor may have been closed ("Back
      // to my room") or another opened. The surface is saved on the server either way,
      // so the room view gets it either way.
      return {
        ...state,
        fixing: null,
        scanPatch: {
          roomId: action.roomId,
          scan: action.scan,
          kind: action.kind,
          n: (state.scanPatch?.n ?? 0) + 1,
          replaced: action.replaced,
        },
      };
    case "restore":
      return {
        ...state,
        fixing: null, // an editor open on the room shown before belongs to that room
        start: null, // a photo started before belongs to it too: the new room view would upload it again
        restore: {
          room: action.room,
          layers: action.layers,
          skirting: action.skirting ?? true,
          n: (state.restore?.n ?? 0) + 1,
        },
        picked: { product: action.product, kind: action.kind },
        browsing: false,
      };
    case "openTile":
      return {
        ...state,
        fixing: null,
        picked: { product: action.product, kind: action.kind },
        browsing: false,
      };
    case "roomDeleted": {
      const fixingIt = state.fixing?.room.id === action.id;
      const showingIt = state.restore?.room.id === action.id;
      if (!fixingIt && !showingIt) return state;
      return {
        ...state,
        fixing: fixingIt ? null : state.fixing,
        ...(showingIt ? { restore: null, picked: null, browsing: true, home: true } : {}),
      };
    }
    case "signedInChanged":
      // What was in the room view was the last person's: their pick (a product of their
      // own), their room, the editor. Signed out on the seller's phone, it stayed on screen
      // for the next person, and the next compose answered 404. The page and the
      // catalogue's tab are not anybody's.
      return { ...initialShell(""), page: state.page, catalogueKind: state.catalogueKind };
  }
}
