import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, ApiError, errorMessage, INVITE_REQUIRED_EVENT, UNAUTHORIZED_EVENT } from '../lib/api';
import { reveal } from '../lib/motion';
import { keys, queryClient, useMe } from '../lib/queries';
import type { AuthConfig, Me } from '../lib/types';
import { leaveQuietly } from '../player/jam';
import { useRadio } from '../player/radio';
import { usePlayer } from '../player/store';
import * as session from './session';

/** Without accounts, signing out only closes the app on this device. */
const SIGNED_OUT_KEY = 'dulidan.auth.signedOut';

interface AuthValue {
  user: Me | undefined;
  signedOut: boolean;
  /** Whether the server works with accounts, null until it has answered for the first time. */
  accounts: boolean | null;
  /** Why the server could not say how to sign in. */
  configError: string | null;
  loadConfig: () => void;
  /** Signed in with an identity that has no account here yet. */
  needsInvite: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  /** Returns false when the address has to be confirmed by mail first. */
  signUp: (email: string, password: string, name: string) => Promise<boolean>;
  /** Opens the app on a server without accounts. */
  enter: () => Promise<void>;
  signOut: () => void;
  register: (code: string) => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

const isSignedOut = (config: AuthConfig | null) =>
  config?.provider === 'local' ? localStorage.getItem(SIGNED_OUT_KEY) === '1' : !session.hasSession();

export function AuthProvider({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState(session.storedConfig);
  const [configError, setConfigError] = useState<string | null>(null);
  const [signedOut, setSignedOut] = useState(() => isSignedOut(config));
  const [needsInvite, setNeedsInvite] = useState(false);
  const { data: user } = useMe(!signedOut);

  const loadConfig = useCallback(() => {
    setConfigError(null);
    api
      .get<AuthConfig>('/auth/config')
      .then((next) => {
        // A session of another project is worthless here.
        if (session.storedConfig()?.url !== next.url) session.endSession();
        session.storeConfig(next);
        setConfig(next);
        setSignedOut(isSignedOut(next));
      })
      .catch((error) => setConfigError(errorMessage(error)));
  }, []);
  useEffect(loadConfig, [loadConfig]);

  const signOut = useCallback(() => {
    leaveQuietly();
    usePlayer.getState().reset();
    useRadio.getState().stop();
    session.endSession();
    localStorage.setItem(SIGNED_OUT_KEY, '1');
    setSignedOut(true);
    setNeedsInvite(false);
    queryClient.clear();
  }, []);

  const enter = useCallback(async () => {
    try {
      queryClient.setQueryData(keys.me, await api.get<Me>('/me'));
    } catch (error) {
      // The layout leads on to the page for the code.
      if (!(error instanceof ApiError && error.code === 'invite_required')) {
        session.endSession();
        throw error;
      }
    }
    localStorage.removeItem(SIGNED_OUT_KEY);
    setSignedOut(false);
    reveal();
  }, []);

  const signIn = useCallback(
    async (email: string, password: string) => {
      await session.signInWithPassword(email, password);
      await enter();
    },
    [enter],
  );

  const signUp = useCallback(
    async (email: string, password: string, name: string) => {
      const ready = await session.signUp(email, password, name);
      if (ready) await enter();
      return ready;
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
    window.addEventListener(UNAUTHORIZED_EVENT, signOut);
    window.addEventListener(INVITE_REQUIRED_EVENT, askForInvite);
    return () => {
      window.removeEventListener(UNAUTHORIZED_EVENT, signOut);
      window.removeEventListener(INVITE_REQUIRED_EVENT, askForInvite);
    };
  }, [signOut]);

  const accounts = config && config.provider !== 'local';
  const value = useMemo(
    () => ({
      user,
      signedOut,
      accounts,
      configError,
      loadConfig,
      needsInvite,
      signIn,
      signUp,
      enter,
      signOut,
      register,
    }),
    [user, signedOut, accounts, configError, loadConfig, needsInvite, signIn, signUp, enter, signOut, register],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider');
  return value;
}
