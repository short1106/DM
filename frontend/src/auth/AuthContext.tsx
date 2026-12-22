import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, ApiError, errorMessage, INVITE_REQUIRED_EVENT, UNAUTHORIZED_EVENT } from '../lib/api';
import { keys, queryClient, useMe } from '../lib/queries';
import { endSession, getToken, hasAccounts, RECOVERY_EVENT, signInWithPassword, startSession } from '../lib/session';
import type { Me } from '../lib/types';
import { leaveQuietly } from '../player/jam';
import { usePlayer } from '../player/store';

const SIGNED_OUT_KEY = 'dulidan.auth.signedOut';

interface AuthValue {
  user: Me | undefined;
  signedOut: boolean;
  /** Signed in with an identity that has no account here yet. */
  needsInvite: boolean;
  /** Came back through the link for a forgotten password. */
  recovering: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  /** Take over a session that exists already, after signing up or choosing a new password. */
  enter: () => Promise<void>;
  signOut: () => void;
  register: (code: string) => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<'starting' | 'ready' | string>('starting');
  const [signedOut, setSignedOut] = useState(false);
  const [needsInvite, setNeedsInvite] = useState(false);
  const [recovering, setRecovering] = useState(false);
  const ready = state === 'ready';
  const { data: user } = useMe(ready && !signedOut);

  const start = useCallback(() => {
    setState('starting');
    startSession()
      .then(() => {
        setSignedOut(hasAccounts() ? !getToken() : localStorage.getItem(SIGNED_OUT_KEY) === '1');
        setState('ready');
      })
      .catch((error) => setState(errorMessage(error)));
  }, []);
  useEffect(start, [start]);

  const signOut = useCallback(() => {
    leaveQuietly();
    usePlayer.getState().reset();
    void endSession();
    localStorage.setItem(SIGNED_OUT_KEY, '1');
    setSignedOut(true);
    setNeedsInvite(false);
    queryClient.clear();
  }, []);

  const enter = useCallback(async () => {
    try {
      const me = await api.get<Me>('/me');
      queryClient.setQueryData(keys.me, me);
    } catch (error) {
      // The app then asks for the code.
      if (!(error instanceof ApiError && error.code === 'invite_required')) throw error;
    }
    localStorage.removeItem(SIGNED_OUT_KEY);
    setRecovering(false);
    setSignedOut(false);
  }, []);

  const signIn = useCallback(
    async (email: string, password: string) => {
      await signInWithPassword(email, password);
      await enter();
    },
    [enter],
  );

  const register = useCallback(async (code: string) => {
    const me = await api.post<Me>('/auth/register', { code });
    // Everything asked for before was refused, so start over.
    await queryClient.resetQueries();
    queryClient.setQueryData(keys.me, me);
    setNeedsInvite(false);
  }, []);

  useEffect(() => {
    const askForInvite = () => setNeedsInvite(true);
    const recover = () => setRecovering(true);
    window.addEventListener(UNAUTHORIZED_EVENT, signOut);
    window.addEventListener(INVITE_REQUIRED_EVENT, askForInvite);
    window.addEventListener(RECOVERY_EVENT, recover);
    return () => {
      window.removeEventListener(UNAUTHORIZED_EVENT, signOut);
      window.removeEventListener(INVITE_REQUIRED_EVENT, askForInvite);
      window.removeEventListener(RECOVERY_EVENT, recover);
    };
  }, [signOut]);

  const value = useMemo(
    () => ({ user, signedOut, needsInvite, recovering, signIn, enter, signOut, register }),
    [user, signedOut, needsInvite, recovering, signIn, enter, signOut, register],
  );
  if (!ready) {
    return (
      <main className="flex min-h-dvh flex-col items-center justify-center gap-4 p-5 text-center">
        <img src="/icon.svg" alt="" className="h-14 w-14" />
        {state === 'starting' ? (
          <p role="status" className="text-mist">
            Wird geladen …
          </p>
        ) : (
          <>
            <p role="alert">{state}</p>
            <button type="button" className="btn" onClick={start}>
              Erneut versuchen
            </button>
          </>
        )}
      </main>
    );
  }
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider');
  return value;
}
