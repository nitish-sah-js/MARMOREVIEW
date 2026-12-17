import { useEffect, useState } from "react";

import { api } from "../api";
import { QUEUE_ASK_MS } from "../lib/roomUpload";

/**
 * An upload's place in the line for the scan: how many rooms are ahead of the one that
 * carries this ticket (null: none, it is not in the line, or nothing is known). Asked
 * again every second and a half while there is a ticket; an ask that fails is ignored,
 * so asking can never fail or delay the upload itself.
 */
export function useQueuePlace(ticket: string | null): number | null {
  const [ahead, setAhead] = useState<number | null>(null);

  useEffect(() => {
    setAhead(null);
    if (!ticket) return;
    let live = true;
    const timer = setInterval(() => {
      api.queuePlace(ticket).then(
        (place) => live && setAhead(place.ahead ?? null),
        () => undefined,
      );
    }, QUEUE_ASK_MS);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [ticket]);

  return ahead;
}
