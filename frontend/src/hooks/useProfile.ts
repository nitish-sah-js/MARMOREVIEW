import { useCallback, useState } from "react";

import { api } from "../api";
import { useAuth } from "../auth";
import { useAsync } from "./useAsync";

/** The signed-in account's own profile: saving its names, changing its password. */
export function useProfile() {
  const { refresh } = useAuth();
  const { busy, error, run } = useAsync();
  const [message, setMessage] = useState<string | null>(null);

  /** Save the name and the shop's name; the page then shows the account again. */
  const saveProfile = useCallback(
    async (displayName: string, shopName: string) => {
      setMessage(null);
      const done = await run(async () => {
        await api.updateProfile({ display_name: displayName, shop_name: shopName });
        await refresh();
        return true;
      });
      if (done) setMessage("Saved.");
      return !!done;
    },
    [refresh, run],
  );

  /** Change the password: every other session of the account ends with it. */
  const savePassword = useCallback(
    async (current: string, next: string) => {
      setMessage(null);
      const done = await run(() => api.changePassword({ current_password: current, new_password: next }));
      if (done) setMessage("The password is changed. Your other sessions have been signed out.");
      return !!done;
    },
    [run],
  );

  return { busy, error, message, saveProfile, savePassword };
}
