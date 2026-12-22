/**
 * The demo rooms on the first screen: the admin's, by kind of room. And the live preview's
 * sample looks, whose photos are Pexels' (free to use).
 */
import type { Preset } from "../api";

/** The kinds of room a demo room may be, in the order of their tabs. */
export const ROOM_KINDS = [
  "Living Room", "Kitchen", "Bathroom", "Outdoor", "Bedroom", "Commercial", "Elevation", "Counter Tops", "Step-Riser",
  "Waterline",
];
const OTHER = "Other";

/** The tabs over the demo rooms: all of them, then each kind that has one. */
export function demoTabs(presets: Preset[]): { name: string; rooms: Preset[] }[] {
  const demo = presets.filter((p) => p.shared);
  const kindOf = (p: Preset) => (p.category && ROOM_KINDS.includes(p.category) ? p.category : OTHER);
  const kinds = [...ROOM_KINDS, OTHER].map((name) => ({ name, rooms: demo.filter((p) => kindOf(p) === name) }));
  return [{ name: "All", rooms: demo }, ...kinds.filter((k) => k.rooms.length > 0)];
}

/** Where a sample photo is, at a width. */
export function demoPhotoUrl(id: number, width = 900): string {
  return `https://images.pexels.com/photos/${id}/pexels-photo-${id}.jpeg?auto=compress&cs=tinysrgb&w=${width}`;
}

export interface PreviewLook {
  photo: number;
  tile: string;
  detail: string;
}

export interface PreviewRoom {
  id: string;
  label: string;
  looks: PreviewLook[];
}

/** The rooms of the live preview, each with the looks to try. */
export const PREVIEW_ROOMS: PreviewRoom[] = [
  {
    id: "living",
    label: "Living Room",
    looks: [
      { photo: 6899344, tile: "Italian Marble", detail: "Glossy · 600×1200" },
      { photo: 6920439, tile: "Herringbone Wood", detail: "Matte · 200×1200" },
      { photo: 7512036, tile: "Natural Oak", detail: "Satin · 190×1200" },
      { photo: 7005457, tile: "Beige Stone", detail: "Glossy · 800×800" },
    ],
  },
  {
    id: "kitchen",
    label: "Kitchen",
    looks: [
      { photo: 6587896, tile: "White Marble", detail: "Glossy · 600×1200" },
      { photo: 7214451, tile: "Warm Wood", detail: "Matte · 200×1200" },
      { photo: 6032398, tile: "Grey Concrete", detail: "Matte · 600×600" },
      { photo: 6508347, tile: "Classic White", detail: "Glossy · 600×600" },
    ],
  },
  {
    id: "bathroom",
    label: "Bathroom",
    looks: [
      { photo: 6207947, tile: "Blue Onyx", detail: "Glossy · 600×1200" },
      { photo: 8082223, tile: "Carrara Marble", detail: "Glossy · 600×1200" },
      { photo: 6585765, tile: "Brown Marble", detail: "Satin · 600×600" },
      { photo: 6444256, tile: "Calacatta White", detail: "Glossy · 600×1200" },
    ],
  },
];
