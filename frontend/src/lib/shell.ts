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

/** The pages, by their hash: the customer's has none. */
export type Page = "customer" | "seller" | "admin" | "login";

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
  /** The share token the link carried (absent: an ordinary room link). */
  share?: string;
}

export interface Shell {
  page: Page;
  /** The catalogue's tab. */
  catalogueKind: Kind;
  /** The form for a tile of the customer's own is open. */
  ownTile: boolean;
  /** The latest pick. The room view stays mounted once there is one. */
  picked: Picked | null;
  /** The catalogue is shown (the room view, if there is one, is hidden behind it). */
  browsing: boolean;
  fixing: Fixing | null;
  scanPatch: ScanPatch | null;
  restore: Restored | null;
  /** The products a seller's share link shows on the room open (not the person's own:
   *  they are not in the catalogue, only in the room view and its editor). */
  shared: Marble[];
}

export type ShellAction =
  | { type: "page"; page: Page }
  | { type: "catalogueKind"; kind: Kind }
  | { type: "ownTile"; open: boolean }
  | { type: "pick"; product: Marble; kind: Kind }
  | { type: "browse" }
  | { type: "fix"; room: Room; surface?: ScanSurface; kind: Kind }
  | { type: "fixCancel" }
  | { type: "fixDone"; scan: Scan; roomId: string; kind: Kind }
  | {
      type: "restore";
      room: Room;
      layers: StoredLayer[];
      skirting?: boolean;
      product: Marble;
      kind: Kind;
      /** what a share link shows on the room, and its token */
      shared?: Marble[];
      share?: string;
    }
  | { type: "openTile"; product: Marble; kind: Kind }
  | { type: "roomDeleted"; id: string }
  /** Somebody else is signed in now (signed out, or in as another account). */
  | { type: "signedInChanged" };

/** The page an address names. A room link or a tile link is the customer's page. */
export function pageOf(hash: string): Page {
  if (hash.startsWith("#admin")) return "admin";
  if (hash.startsWith("#seller")) return "seller";
  if (hash.startsWith("#login")) return "login";
  return "customer";
}

export function initialShell(hash: string): Shell {
  return {
    page: pageOf(hash),
    catalogueKind: "floor",
    ownTile: false,
    picked: null,
    browsing: true,
    fixing: null,
    scanPatch: null,
    restore: null,
    shared: [],
  };
}

export function shellReducer(state: Shell, action: ShellAction): Shell {
  switch (action.type) {
    case "page":
      return { ...state, page: action.page };
    case "catalogueKind":
      return { ...state, catalogueKind: action.kind };
    case "ownTile":
      return { ...state, ownTile: action.open };
    case "pick":
      // an editor open on the pick before belongs to that pick
      return { ...state, fixing: null, picked: { product: action.product, kind: action.kind }, browsing: false };
    case "browse":
      return { ...state, browsing: true };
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
        },
      };
    case "restore":
      return {
        ...state,
        fixing: null, // an editor open on the room shown before belongs to that room
        ownTile: false,
        restore: {
          room: action.room,
          layers: action.layers,
          skirting: action.skirting ?? true,
          n: (state.restore?.n ?? 0) + 1,
          ...(action.share ? { share: action.share } : {}),
        },
        picked: { product: action.product, kind: action.kind },
        browsing: false,
        // a share shows its products on its own room only: another room starts without them
        shared: action.shared ?? [],
      };
    case "openTile":
      return {
        ...state,
        fixing: null,
        ownTile: false,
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
        ...(showingIt ? { restore: null, picked: null, browsing: true, shared: [] } : {}),
      };
    }
    case "signedInChanged":
      // What was on the customer side was the last person's: their pick (maybe a private
      // product of theirs), their room, the editor, the tiles a share showed them. Signed
      // out on the seller's phone, it stayed on screen for the next person, and the next
      // compose answered 404. The page and the catalogue's tab are not anybody's.
      return { ...initialShell(""), page: state.page, catalogueKind: state.catalogueKind };
  }
}
