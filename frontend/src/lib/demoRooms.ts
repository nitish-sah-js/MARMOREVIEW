/**
 * The home page's sample content: demo rooms to start from and the looks the live preview
 * cycles through. Photos are Pexels' (free to use); the counts and the style names are
 * only the page's own labels. Placeholders for now: a demo room is a photo the page loads
 * and hands to the room view as if the seller had uploaded it.
 */

/** Where a demo photo is, at a width. */
export function demoPhotoUrl(id: number, width = 900): string {
  return `https://images.pexels.com/photos/${id}/pexels-photo-${id}.jpeg?auto=compress&cs=tinysrgb&w=${width}`;
}

export interface DemoCategory {
  id: string;
  name: string;
  count: number;
  photos: number[];
}

export const CATEGORIES: DemoCategory[] = [
  { id: "living", name: "Living Room", count: 18, photos: [6920439, 1669799, 7512036, 6899344, 7018401, 6758778] },
  { id: "kitchen", name: "Kitchen", count: 24, photos: [7214451, 7214463, 6032398, 6969864, 6587896, 6508347] },
  { id: "bathroom", name: "Bathroom", count: 25, photos: [6207947, 6207818, 8082195, 6585765, 7227646, 6444256] },
  { id: "outdoor", name: "Outdoor", count: 14, photos: [34952294, 23669335, 34733982, 7031595, 9976121, 259597] },
  { id: "bedroom", name: "Bedroom", count: 26, photos: [6585619, 7535006, 6186810, 6186815, 6588577, 6438767] },
  { id: "commercial", name: "Commercial", count: 23, photos: [7534177, 6794925, 6899397, 7511753, 6899395, 6899401] },
  { id: "elevation", name: "Elevation", count: 9, photos: [7031595, 9976121, 259588, 259597, 23669335, 34952294] },
  { id: "counter", name: "Counter Tops", count: 10, photos: [10012750, 6890396, 6636316, 7214463, 6956843, 6436799] },
  { id: "step", name: "Step-Riser", count: 5, photos: [7909623, 28434879, 14602528, 1669799, 7031595, 9976121] },
  { id: "waterline", name: "Waterline", count: 6, photos: [32503669, 16495857, 15508636, 2672633, 6207947, 6444256] },
];

export const STYLES = ["Modern", "Classic", "Minimal", "Luxury", "Compact", "Bright"];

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
