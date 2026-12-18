/** The joint's width range the server accepts (`schemas.py`: 0-20 mm). */
export const GROUT_MIN_MM = 0;
export const GROUT_MAX_MM = 20;
export const GROUT_STEP_MM = 0.5;

/** The joint colours laid most often (whites, creams, greys, greens, browns, darks): five to a row. */
export const GROUT_COLORS: { hex: string; name: string }[] = [
  { hex: "#ffffff", name: "White" },
  { hex: "#e4dbd2", name: "Pearl" },
  { hex: "#e3dfd3", name: "Ivory" },
  { hex: "#d0d0b4", name: "Sage" },
  { hex: "#bb9b72", name: "Sand" },
  { hex: "#a98f6b", name: "Tan" },
  { hex: "#e7e8e3", name: "Mist" },
  { hex: "#f8f5f1", name: "Alabaster" },
  { hex: "#ded5d4", name: "Blush grey" },
  { hex: "#cbcbcb", name: "Silver" },
  { hex: "#cfcdb2", name: "Linen" },
  { hex: "#bcbcbc", name: "Light grey" },
  { hex: "#a0a096", name: "Stone" },
  { hex: "#8f8f7c", name: "Olive grey" },
  { hex: "#e4d6c0", name: "Biscuit" },
  { hex: "#e6e6e6", name: "Cloud" },
  { hex: "#cbc5ab", name: "Putty" },
  { hex: "#c09489", name: "Terracotta" },
  { hex: "#5f3f37", name: "Chocolate" },
  { hex: "#4b463f", name: "Umber" },
  { hex: "#847a77", name: "Taupe" },
  { hex: "#616b74", name: "Slate" },
  { hex: "#8f8f8f", name: "Grey" },
  { hex: "#a8a8a8", name: "Ash" },
  { hex: "#3a3a3a", name: "Charcoal" },
];

/** Is this colour one of the palette's (the one picked is shown as chosen)? */
export function sameColor(a: string, b: string): boolean {
  return a.trim().toLowerCase() === b.trim().toLowerCase();
}
