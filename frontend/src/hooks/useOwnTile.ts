import { useCallback } from "react";

import { api, type Marble, type Surface } from "../api";
import { downscaleImage } from "../lib/image";
import { useAsync } from "./useAsync";

/**
 * A customer's own tile: its photo and its real size. The server keeps it to the
 * customer's own session (a cookie): the browser never says who it is.
 */
export function useOwnTile() {
  const { busy, error, run } = useAsync();

  /** Send the tile; answers the product it became, or `undefined` when that failed. */
  const add = useCallback(
    (file: File, widthMm: number, heightMm: number, surface: Surface): Promise<Marble | undefined> =>
      run(async () => {
        const blob = await downscaleImage(file);
        const form = new FormData();
        form.append("image", blob, "tile.jpg");
        form.append("name", "My tile");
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
