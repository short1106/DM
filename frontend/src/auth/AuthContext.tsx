import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, ApiError, INVITE_REQUIRED_EVENT, TOKEN_KEY, UNAUTHORIZED_EVENT } from '../lib/api';
import { keys, queryClient, useMe } from '../lib/queries';
import type { Me } from '../lib/types';
import { usePlayer } from '../player/store';

const SIGNED_OUT_KEY = 'dulidan.auth.signedOut';

interface AuthValue {
  user: Me | undefined;
  signedOut: boolean;
  /** Signed in with an identity that has no account here yet. */
  needsInvite: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => void;
  register: (code: string) => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [signedOut, setSignedOut] = useState(() => localStorage.getItem(SIGNED_OUT_KEY) === '1');
  const [needsInvite, setNeedsInvite] = useState(false);
  const { data: user } = useMe(!signedOut);

  const signOut = useCallback(() => {
    usePlayer.getState().reset();
    localStorage.removeItem(TOKEN_KEY);
    localStorage.setItem(SIGNED_OUT_KEY, '1');
    setSignedOut(true);
    setNeedsInvite(false);
    queryClient.clear();
  }, []);

  const signIn = useCallback(async (_email: string, _password: string) => {
    // TODO: exchange the credentials for a session with supabase.auth.signInWithPassword() and
    // store session.access_token under TOKEN_KEY. The local provider accepts everyone as is.
    try {
      const me = await api.get<Me>('/me');
      localStorage.removeItem(SIGNED_OUT_KEY);
      queryClient.setQueryData(keys.me, me);
      setSignedOut(false);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        throw new Error('Der Server verlangt ein Konto, aber es ist noch kein Anmeldedienst angebunden.');
      }
      if (error instanceof ApiError && error.code === 'invite_required') {
        localStorage.removeItem(SIGNED_OUT_KEY);
        setSignedOut(false);
        return;
      }
      throw error;
    }
  }, []);

  const register = useCallback(async (code: string) => {
    const me = await api.post<Me>('/auth/register', { code });
    // Everything asked for before was refused, so start over.
    await queryClient.resetQueries();
    queryClient.setQueryData(keys.me, me);
    setNeedsInvite(false);
  }, []);

  useEffect(() => {
    const askForInvite = () => setNeedsInvite(true);
    window.addEventListener(UNAUTHORIZED_EVENT, signOut);
    window.addEventListener(INVITE_REQUIRED_EVENT, askForInvite);
    return () => {
      window.removeEventListener(UNAUTHORIZED_EVENT, signOut);
      window.removeEventListener(INVITE_REQUIRED_EVENT, askForInvite);
    };
  }, [signOut]);

  const value = useMemo(
    () => ({ user, signedOut, needsInvite, signIn, signOut, register }),
    [user, signedOut, needsInvite, signIn, signOut, register],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider');
  return value;
}
