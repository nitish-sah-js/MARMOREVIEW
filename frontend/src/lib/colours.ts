/** The colours a seller can give a tile (the server's `products.COLOURS`): the filter's and the form's choices. */
export const TILE_COLOURS = [
  { key: "white", label: "White", hex: "#f5f3ee" },
  { key: "grey", label: "Grey", hex: "#9a9a9a" },
  { key: "black", label: "Black", hex: "#2b2b2b" },
  { key: "beige", label: "Beige", hex: "#d8c7a6" },
  { key: "brown", label: "Brown", hex: "#7a5236" },
  { key: "blue", label: "Blue", hex: "#5c8fb5" },
  { key: "green", label: "Green", hex: "#6f9577" },
  { key: "red", label: "Red", hex: "#b4503c" },
  { key: "yellow", label: "Yellow", hex: "#e0b84a" },
  { key: "multi", label: "Multi", hex: "conic-gradient(#d9534f, #f0ad4e, #5cb85c, #5bc0de, #8a6fd1, #d9534f)" },
] as const;

export type TileColour = (typeof TILE_COLOURS)[number]["key"];

export const colourLabel = (key: string): string => TILE_COLOURS.find((c) => c.key === key)?.label ?? key;

/** The longest a collection's name may be (the server's `MAX_COLLECTION_CHARS`). */
export const MAX_COLLECTION_CHARS = 60;
