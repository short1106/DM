import { AuthClient, type AuthError } from '@supabase/auth-js';
import type { AuthConfig } from './types';

/**
 * The Supabase session. Without accounts there is none, and all of this does nothing.
 *
 * `token` mirrors the current access token, because stream URLs are built synchronously.
 */
let client: InstanceType<typeof AuthClient> | null = null;
let token: string | null = null;
let expiresAt = 0;
let starting: Promise<void> | null = null;

export const RECOVERY_EVENT = 'dulidan:password-recovery';

async function start(): Promise<void> {
  const response = await fetch('/api/auth/config');
  if (!response.ok) throw new Error('Der Server ist nicht erreichbar. Prüfe deine Verbindung.');
  const config: AuthConfig = await response.json();
  if (config.provider !== 'supabase') return;
  const auth = new AuthClient({
    url: `${config.supabase_url}/auth/v1`,
    headers: { apikey: config.supabase_key },
    storageKey: 'dulidan.auth',
    flowType: 'implicit',
    detectSessionInUrl: true,
  });
  auth.onAuthStateChange((event, session) => {
    token = session?.access_token ?? null;
    expiresAt = session?.expires_at ?? 0;
    if (event === 'PASSWORD_RECOVERY') window.dispatchEvent(new Event(RECOVERY_EVENT));
  });
  const { data } = await auth.getSession();
  token = data.session?.access_token ?? null;
  expiresAt = data.session?.expires_at ?? 0;
  // Started by hand it also runs in the background, where music plays for hours.
  await auth.startAutoRefresh();
  client = auth;
}

/** Has to be done before the first request. A failure is tried again with the next one. */
export function startSession(): Promise<void> {
  starting ??= start().catch((error) => {
    starting = null;
    throw error;
  });
  return starting;
}

export const getToken = (): string | null => token;

export const hasAccounts = (): boolean => client !== null;

/** The token for a request, renewed first if it is about to expire. */
export async function freshToken(): Promise<string | null> {
  await startSession();
  if (client && token && expiresAt * 1000 < Date.now() + 30_000) await client.getSession();
  return token;
}

/** After the server refused the token. Returns whether there is a new one. */
export async function renewToken(): Promise<boolean> {
  if (!client) return false;
  const { data } = await client.refreshSession();
  return data.session !== null;
}

const MESSAGES: Record<string, string> = {
  invalid_credentials: 'E-Mail oder Passwort stimmt nicht.',
  email_not_confirmed: 'Bestätige zuerst deine E-Mail-Adresse, der Link ist in deinem Postfach.',
  user_already_exists: 'Für diese Adresse gibt es schon ein Konto. Melde dich an.',
  weak_password: 'Das Passwort ist zu schwach. Nimm mindestens 8 Zeichen.',
  same_password: 'Das ist dein bisheriges Passwort. Nimm ein neues.',
  over_email_send_rate_limit: 'Es wurden zu viele E-Mails verschickt. Versuche es in einer Stunde erneut.',
  over_request_rate_limit: 'Zu viele Versuche. Warte ein paar Minuten.',
  signup_disabled: 'Neue Konten sind in Supabase gerade ausgeschaltet.',
  email_address_invalid: 'Diese E-Mail-Adresse ist ungültig.',
};

function check(error: AuthError | null): void {
  if (!error) return;
  if (error.name === 'AuthRetryableFetchError') throw new Error('Der Anmeldedienst ist nicht erreichbar.');
  throw new Error(MESSAGES[error.code ?? ''] ?? `Die Anmeldung ist fehlgeschlagen (${error.message}).`);
}

export async function signInWithPassword(email: string, password: string): Promise<void> {
  if (!client) return;
  check((await client.signInWithPassword({ email, password })).error);
}

/** Returns false if the address has to be confirmed first. */
export async function signUp(email: string, password: string): Promise<boolean> {
  if (!client) return true;
  const { data, error } = await client.signUp({
    email,
    password,
    options: { emailRedirectTo: window.location.origin },
  });
  check(error);
  // Supabase does not say so openly, but an existing account comes back without identities.
  if (data.user && !data.user.identities?.length) throw new Error(MESSAGES.user_already_exists);
  return data.session !== null;
}

export async function requestPasswordReset(email: string): Promise<void> {
  if (!client) return;
  check((await client.resetPasswordForEmail(email, { redirectTo: `${window.location.origin}/login` })).error);
}

export async function setPassword(password: string): Promise<void> {
  if (!client) return;
  check((await client.updateUser({ password })).error);
}

/** Ends the session on this device only. */
export async function endSession(): Promise<void> {
  token = null;
  await client?.signOut({ scope: 'local' });
}
