import { useSyncExternalStore } from "react";

const subscribe = (notify: () => void) => {
  window.addEventListener("hashchange", notify);
  return () => window.removeEventListener("hashchange", notify);
};
const current = () => window.location.hash;

/** The address's hash, followed as it changes. */
export function useHash(): string {
  return useSyncExternalStore(subscribe, current);
}
