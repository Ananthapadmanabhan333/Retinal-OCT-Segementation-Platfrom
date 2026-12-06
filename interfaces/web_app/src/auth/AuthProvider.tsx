import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, type ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { api, ApiError, onUnauthorized, setCsrfToken } from "@/lib/api";
import { keys, useMe } from "@/lib/queries";
import type { Me } from "@/lib/schemas";
import { Loading } from "@/components/ui";

type AuthValue = {
  me: Me | null;
  loading: boolean;
  can: (perm: string) => boolean;
  refresh: () => Promise<unknown>;
  signOut: () => Promise<void>;
};

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const meQuery = useMe();
  const me = meQuery.data ?? null;

  useEffect(() => {
    setCsrfToken(me?.csrf_token ?? null);
  }, [me?.csrf_token]);

  useEffect(
    () =>
      onUnauthorized(() => {
        setCsrfToken(null);
        // Reset (not just invalidate) so the cached identity is dropped and RequireAuth redirects.
        void qc.resetQueries({ queryKey: keys.me });
      }),
    [qc],
  );

  const signOut = useCallback(async () => {
    try {
      await api.post("/auth/logout");
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 401)) throw err;
    }
    setCsrfToken(null);
    qc.removeQueries({ predicate: (q) => q.queryKey[0] !== keys.me[0] });
    await qc.resetQueries({ queryKey: keys.me });
  }, [qc]);

  const value = useMemo<AuthValue>(
    () => ({
      me,
      loading: meQuery.isPending,
      can: (perm) => !!me && me.stage === "full" && me.permissions.includes(perm),
      refresh: () => meQuery.refetch(),
      signOut,
    }),
    [me, meQuery, signOut],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}

/** Signed in with a complete session, otherwise to the sign-in page (which resumes any pending step). */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { me, loading } = useAuth();
  const location = useLocation();
  if (loading) {
    return (
      <div className="grid min-h-screen place-items-center">
        <Loading label="Checking your session" />
      </div>
    );
  }
  if (!me || me.stage !== "full") {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }
  return <>{children}</>;
}

export function RequirePermission({ perm, children }: { perm: string; children: ReactNode }) {
  const { can } = useAuth();
  if (!can(perm)) {
    return (
      <div className="mx-auto max-w-xl py-16">
        <h1 className="text-lg">You do not have access to this page</h1>
        <p className="mt-2 text-muted">
          It requires the <code className="font-mono text-sm">{perm}</code> permission. Ask an administrator to change your role if you
          need it.
        </p>
      </div>
    );
  }
  return <>{children}</>;
}
