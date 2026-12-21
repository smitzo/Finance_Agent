import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, configureApi } from "../lib/api";
import { DEMO_READ_ONLY, can, isDemoUserId, type Permission } from "../lib/permissions";
import type { AuthResponse, Session, SignupInput } from "../types";

const STORAGE_KEY = "freightflow-session";

type AuthContextValue = {
  session: Session | null;
  /** Message shown on the sign-in screen after an expired or revoked session. */
  notice: string | null;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (input: SignupInput) => Promise<void>;
  /** Completes single sign-on with the one-time ticket from the provider redirect. */
  completeSso: (ticket: string) => Promise<void>;
  signOut: () => Promise<void>;
  /** Whether the role allows the permission (decides what is shown). */
  can: (permission: Permission) => boolean;
  /** Whether the session may change it: false for workspace-wide settings in the shared demo. */
  canChange: (permission: Permission) => boolean;
  isDemo: boolean;
  clearNotice: () => void;
};

const AuthContext = createContext<AuthContextValue | null>(null);

function readStored(): Session | null {
  const raw = sessionStorage.getItem(STORAGE_KEY);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Session;
    if (!parsed.token || !parsed.user || !parsed.tenantId) return null;
    if (parsed.expiresAt && new Date(parsed.expiresAt).getTime() < Date.now()) return null;
    return parsed;
  } catch {
    return null;
  }
}

function toSession(response: AuthResponse): Session {
  return {
    token: response.token,
    expiresAt: response.expires_at,
    tenantId: response.user.tenant_id,
    user: response.user,
  };
}

export function AuthProvider({ children }: { children: ReactNode }) {
  // The API client is configured synchronously whenever the session changes:
  // child effects run before this provider's effects, so configuring it in an
  // effect would let the first page requests go out without the new token.
  const unauthorized = useRef<() => void>(() => undefined);
  const [session, setSession] = useState<Session | null>(() => {
    const stored = readStored();
    configureApi(stored, () => unauthorized.current());
    return stored;
  });
  const [notice, setNotice] = useState<string | null>(null);

  const persist = useCallback((next: Session | null) => {
    if (next) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    else sessionStorage.removeItem(STORAGE_KEY);
    configureApi(next, () => unauthorized.current());
    setSession(next);
  }, []);

  unauthorized.current = () => {
    persist(null);
    setNotice("Your session expired or was revoked. Please sign in again.");
  };

  // Expire proactively when the token lifetime ends while the tab is open.
  useEffect(() => {
    if (!session?.expiresAt) return undefined;
    const remaining = new Date(session.expiresAt).getTime() - Date.now();
    if (remaining <= 0) return undefined;
    const handle = window.setTimeout(() => {
      persist(null);
      setNotice("Your session expired. Please sign in again.");
    }, Math.min(remaining, 2_147_000_000));
    return () => window.clearTimeout(handle);
  }, [session?.expiresAt, persist]);

  const value = useMemo<AuthContextValue>(
    () => ({
      session,
      notice,
      signIn: async (email, password) => {
        const response = await api.login(email.trim(), password);
        setNotice(null);
        persist(toSession(response));
      },
      signUp: async (input) => {
        const response = await api.signup(input);
        setNotice(null);
        persist(toSession(response));
      },
      completeSso: async (ticket) => {
        const response = await api.ssoExchange(ticket);
        setNotice(null);
        persist(toSession(response));
        window.location.hash = "#/overview";
      },
      signOut: async () => {
        try {
          await api.logout();
        } catch {
          // The local session is cleared regardless; the token expires server-side.
        }
        persist(null);
        window.location.hash = "";
      },
      can: (permission) => can(session?.user.role, permission),
      canChange: (permission) =>
        can(session?.user.role, permission) && !(isDemoUserId(session?.user.id) && DEMO_READ_ONLY.includes(permission)),
      isDemo: isDemoUserId(session?.user.id),
      clearNotice: () => setNotice(null),
    }),
    [session, notice, persist],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
