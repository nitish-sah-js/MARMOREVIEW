const KEY = "mv-session";
let memory: string | null = null;

function randomId(): string {
  return Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
}

/** Anonymous per-tab id; scopes a customer's own tiles to their visit. */
export function sessionId(): string {
  try {
    let id = sessionStorage.getItem(KEY);
    if (!id) {
      id = memory ?? randomId();
      sessionStorage.setItem(KEY, id);
    }
    memory = id;
    return id;
  } catch {
    memory ??= randomId();
    return memory;
  }
}
