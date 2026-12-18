import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setUnauthorizedHandler, type User } from "./api";

interface AuthValue {
  /** The signed-in account (null: nobody is signed in). */
  user: User | null;
  /** Whether the server has answered yet (the app waits before it routes). */
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  signup: (body: { email: string; password: string; display_name?: string; shop_name?: string; phone?: string; phone_is_whatsapp?: boolean }) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthValue>({
  user: null,
  loading: true,
  login: async () => {},
  signup: async () => {},
  logout: async () => {},
  refresh: async () => {},
});

/** Holds the signed-in account. The session itself is an httpOnly cookie: the
 *  browser never holds the token, so a page cannot read it. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      setUser(await api.me());
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // A session that ended on the server (it expired, the password was changed elsewhere):
  // the next call that needs it answers 401, and the page stops showing the account.
  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null));
    return () => setUnauthorizedHandler(null);
  }, []);

  const value = useMemo<AuthValue>(
    () => ({
      user,
      loading,
      login: async (email, password) => setUser(await api.login({ email, password })),
      signup: async (body) => setUser(await api.signup(body)),
      logout: async () => {
        await api.logout();
        setUser(null);
      },
      refresh,
    }),
    [user, loading, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

/** The signed-in account and what to do about it. */
export const useAuth = () => useContext(AuthContext);
