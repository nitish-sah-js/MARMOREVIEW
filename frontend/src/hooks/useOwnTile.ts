import { useCallback } from "react";

import { api, type Marble, type Kind } from "../api";
import { downscaleImage } from "../lib/image";
import { useAsync } from "./useAsync";

/** The name a customer's tile gets when they type none: "My floor tile 600×600". */
export function defaultTileName(surface: Kind, widthMm: number, heightMm: number): string {
  return `My ${surface} tile ${widthMm}×${heightMm}`;
}

/**
 * A customer's own tile: its photo and its real size. The server keeps it to the
 * customer's own session (a cookie): the browser never says who it is.
 */
export function useOwnTile() {
  const { busy, error, run } = useAsync();

  /** Send the tile; answers the product it became, or `undefined` when that failed.
   *  `name` is the customer's, else one made from the surface and the size: every
   *  upload was "My tile", so a floor and a wall layer read the same in the room. */
  const add = useCallback(
    (file: File, widthMm: number, heightMm: number, surface: Kind, name = ""): Promise<Marble | undefined> =>
      run(async () => {
        const blob = await downscaleImage(file);
        const form = new FormData();
        form.append("image", blob, "tile.jpg");
        form.append("name", name.trim() || defaultTileName(surface, widthMm, heightMm));
        form.append("width_mm", String(widthMm));
        form.append("height_mm", String(heightMm));
        form.append("finish", "polished");
        form.append("surfaces", surface);
        return api.createMarble(form);
      }),
    [run],
  );

  return { busy, error, add };
}
