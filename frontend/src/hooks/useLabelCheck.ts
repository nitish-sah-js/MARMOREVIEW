/** The model check of a room (the admin's, `lib/labelCheck.ts`): read when switched on, again when the scan changes. */
import { useEffect, useState } from "react";

import { api, type LabelCheck } from "../api";
import type { CheckMaps } from "../lib/labelCheck";
import { loadGrey } from "./useSurfaceMap";

export interface LabelCheckState {
  check: LabelCheck | null;
  maps: CheckMaps | null;
  error: string | null;
  loading: boolean;
}

const NONE: LabelCheckState = { check: null, maps: null, error: null, loading: false };

/** `version` stands for the scan: a fix asks again. Nothing is asked while `enabled` is false. */
export function useLabelCheck(roomId: string | null, version: number, enabled: boolean): LabelCheckState {
  const [state, setState] = useState<LabelCheckState>(NONE);
  useEffect(() => {
    if (!roomId || !enabled) return setState(NONE);
    let live = true;
    setState({ ...NONE, loading: true });
    (async () => {
      const check = await api.labelCheck(roomId);
      const [codes, ours, classes] = await Promise.all([
        loadGrey(check.codes_png),
        loadGrey(check.ours_png),
        check.classes_png ? loadGrey(check.classes_png) : Promise.resolve(null),
      ]);
      if (!codes || !ours) throw new Error("The check's pictures could not be read.");
      const maps: CheckMaps = { width: codes.width, height: codes.height, codes: codes.grey, ours: ours.grey,
        classes: classes?.grey ?? null };
      if (live) setState({ check, maps, error: null, loading: false });
    })().catch((e: unknown) => {
      if (live) setState({ ...NONE, error: e instanceof Error ? e.message : "The model check failed." });
    });
    return () => {
      live = false;
    };
  }, [roomId, version, enabled]);
  return state;
}
