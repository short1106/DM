import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, ApiError, TOKEN_KEY, UNAUTHORIZED_EVENT } from '../lib/api';
import { keys, queryClient, useMe } from '../lib/queries';
import type { Me } from '../lib/types';
import { usePlayer } from '../player/store';

const SIGNED_OUT_KEY = 'dulidan.auth.signedOut';

interface AuthValue {
  user: Me | undefined;
  signedOut: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [signedOut, setSignedOut] = useState(() => localStorage.getItem(SIGNED_OUT_KEY) === '1');
  const { data: user } = useMe(!signedOut);

  const signOut = useCallback(() => {
    usePlayer.getState().reset();
    localStorage.removeItem(TOKEN_KEY);
    localStorage.setItem(SIGNED_OUT_KEY, '1');
    setSignedOut(true);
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
      throw error;
    }
  }, []);

  useEffect(() => {
    window.addEventListener(UNAUTHORIZED_EVENT, signOut);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, signOut);
  }, [signOut]);

  const value = useMemo(() => ({ user, signedOut, signIn, signOut }), [user, signedOut, signIn, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider');
  return value;
}
