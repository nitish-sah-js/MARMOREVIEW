import { useCallback, useEffect, useState } from "react";

function read<T>(key: string, fallback: T, valid: (v: unknown) => v is T): T {
  try {
    const raw = localStorage.getItem(key);
    if (raw === null) return fallback;
    const value: unknown = JSON.parse(raw);
    return valid(value) ? value : fallback;
  } catch {
    return fallback; // no storage (a private window) or not what was written: the default
  }
}

/** A state kept in the browser (`localStorage`) under `key`. A key that changes (another person signed
 *  in) reads that key's value; a value that is not what `valid` accepts is not used. */
export function useStored<T>(key: string, fallback: T, valid: (v: unknown) => v is T): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => read(key, fallback, valid));
  useEffect(() => {
    setValue(read(key, fallback, valid));
    // fallback and valid are the caller's constants
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = useCallback(
    (next: T) => {
      setValue(next);
      try {
        localStorage.setItem(key, JSON.stringify(next));
      } catch {
        // kept for this visit only
      }
    },
    [key],
  );
  return [value, set];
}
