/**
 * The Dulidan account: one sign-in for all Dulidan apps, kept in a shared Supabase project.
 * The rules come from `supabase/KONTO.md` of Dulidan Web and must not change, otherwise the
 * password stops working here. Dulidan Music stores nothing in the encrypted vault, so it never
 * derives the keys for it and has none to protect.
 */
import type { AuthConfig } from '../lib/types';

const SESSION_KEY = 'dulidan.auth.session';
const CONFIG_KEY = 'dulidan.auth.config';
const ROUNDS = 100_000;
export const MIN_PASSWORD_LENGTH = 8;
/** Renew this long before the token expires, so that a song started now can load to its end. */
const RENEW_BEFORE = 10 * 60_000;

interface Session {
  access: string;
  refresh: string;
  /** Milliseconds, by the clock of this device. */
  expires: number;
}

interface TokenResponse {
  access_token?: string;
  refresh_token?: string;
  expires_in?: number;
  /** Empty when the address already has an account and confirmation mails are on. */
  identities?: unknown[];
}

export class AccountError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

function read<T>(key: string): T | null {
  try {
    return JSON.parse(localStorage.getItem(key) ?? 'null');
  } catch {
    return null;
  }
}

// --- Password --------------------------------------------------------------------------------

const normEmail = (email: string) => email.normalize('NFC').trim().toLowerCase();
const normPassword = (password: string) => password.normalize('NFC');

/** What Supabase gets as the password. The real one never leaves this device. */
export async function authPassword(email: string, password: string): Promise<string> {
  const encode = (text: string) => new TextEncoder().encode(text);
  const secret = encode(normPassword(password));
  const salt = encode(`dulidan-auth:${normEmail(email)}`);
  let bytes: Uint8Array;
  if (window.crypto.subtle) {
    const key = await crypto.subtle.importKey('raw', secret, 'PBKDF2', false, ['deriveBits']);
    const params = { name: 'PBKDF2', hash: 'SHA-256', salt, iterations: ROUNDS };
    bytes = new Uint8Array(await crypto.subtle.deriveBits(params, key, 256));
  } else {
    // Browsers hide WebCrypto on plain http, which is how phones open the app in the home network.
    const [{ pbkdf2Async }, { sha256 }] = await Promise.all([
      import('@noble/hashes/pbkdf2.js'),
      import('@noble/hashes/sha2.js'),
    ]);
    bytes = await pbkdf2Async(sha256, secret, salt, { c: ROUNDS, dkLen: 32 });
  }
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

// --- Configuration ---------------------------------------------------------------------------

/** The last known answer of the server, so that the installed app opens without waiting. */
export const storedConfig = () => read<AuthConfig>(CONFIG_KEY);
export const storeConfig = (config: AuthConfig) => localStorage.setItem(CONFIG_KEY, JSON.stringify(config));

// --- Supabase --------------------------------------------------------------------------------

function explain(status: number, message: string): string {
  if (/invalid login credentials|invalid_credentials/i.test(message)) return 'E-Mail oder Passwort falsch.';
  if (/already registered|user_already_exists/i.test(message)) return 'Für diese E-Mail gibt es schon ein Dulidan-Konto. Melde dich damit an.';
  if (/not confirmed/i.test(message)) return 'Tippe zuerst auf den Link in der Bestätigungs-Mail.';
  if (/invalid.*email|email.*invalid|validate email/i.test(message)) return 'Diese E-Mail-Adresse ist ungültig.';
  if (/signups? not allowed|signup.*disabled/i.test(message)) return 'Neue Konten sind gerade ausgeschaltet.';
  if (status === 429 || /rate limit|too many/i.test(message)) return 'Zu viele Versuche. Warte kurz und versuche es noch einmal.';
  if (status >= 500) return 'Der Anmeldedienst hat gerade eine Störung. Versuche es gleich noch einmal.';
  return message || 'Die Anmeldung hat nicht geklappt.';
}

async function supabase(path: string, body?: unknown, token?: string): Promise<TokenResponse> {
  const config = storedConfig();
  if (!config) throw new AccountError('Der Server ist nicht erreichbar. Prüfe deine Verbindung.', 0);
  // The publishable key is not a token and belongs into this header only.
  const headers: Record<string, string> = { apikey: config.key, 'Content-Type': 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;
  let response: Response;
  try {
    response = await fetch(`${config.url}/auth/v1/${path}`, { method: 'POST', headers, body: JSON.stringify(body) });
  } catch {
    throw new AccountError('Der Anmeldedienst ist nicht erreichbar. Prüfe deine Verbindung.', 0);
  }
  const payload = await response.json().catch(() => null);
  if (response.ok) return payload ?? {};
  const message = [payload?.error_code, payload?.msg ?? payload?.error_description ?? payload?.message]
    .filter(Boolean)
    .join(' ');
  const text = explain(response.status, message);
  throw new AccountError(text === message ? (payload?.msg ?? text) : text, response.status);
}

function keep({ access_token, refresh_token, expires_in }: TokenResponse): string {
  if (!access_token || !refresh_token) throw new AccountError('Die Anmeldung hat nicht geklappt.', 0);
  const session: Session = {
    access: access_token,
    refresh: refresh_token,
    expires: Date.now() + (expires_in ?? 3600) * 1000,
  };
  localStorage.setItem(SESSION_KEY, JSON.stringify(session));
  return access_token;
}

export async function signInWithPassword(email: string, password: string): Promise<void> {
  const secret = await authPassword(email, password);
  keep(await supabase('token?grant_type=password', { email: normEmail(email), password: secret }));
}

/** Returns false when the address has to be confirmed by mail first. */
export async function signUp(email: string, password: string, name: string): Promise<boolean> {
  const secret = await authPassword(email, password);
  const data = { name: name.trim().slice(0, 60) };
  const answer = await supabase('signup', { email: normEmail(email), password: secret, data });
  if (answer.access_token) {
    keep(answer);
    return true;
  }
  if (answer.identities?.length === 0) throw new AccountError(explain(422, 'user_already_exists'), 422);
  return false;
}

export const hasSession = () => read<Session>(SESSION_KEY) !== null;

/** Ends the session on this device only, other Dulidan apps stay signed in. */
export function endSession(): void {
  const session = read<Session>(SESSION_KEY);
  localStorage.removeItem(SESSION_KEY);
  if (session) void supabase('logout?scope=local', {}, session.access).catch(() => undefined);
}

// --- Token -----------------------------------------------------------------------------------

/** The token as it is, for media elements that cannot wait. */
export const currentToken = () => read<Session>(SESSION_KEY)?.access ?? null;

const lifetime = () => {
  const session = read<Session>(SESSION_KEY);
  return session ? session.expires - Date.now() : Infinity;
};
/** Whether the token can be used right away. */
export const isTokenValid = () => lifetime() > 30_000;

let renewal: Promise<string | null> | null = null;

/** A new token, or null when the session is over. Throws when the service cannot be reached. */
export function renewToken(): Promise<string | null> {
  renewal ??= (async () => {
    const session = read<Session>(SESSION_KEY);
    if (!session) return null;
    try {
      return keep(await supabase('token?grant_type=refresh_token', { refresh_token: session.refresh }));
    } catch (error) {
      if (!(error instanceof AccountError) || ![400, 401, 403].includes(error.status)) throw error;
      // Another tab may have been faster, every refresh token works only once.
      const now = read<Session>(SESSION_KEY);
      return now && now.refresh !== session.refresh ? now.access : null;
    }
  })().finally(() => (renewal = null));
  return renewal;
}

/** The token for a request, renewed in time. */
export async function freshToken(): Promise<string | null> {
  if (lifetime() > RENEW_BEFORE) return currentToken();
  if (!isTokenValid()) return renewToken();
  // Still good for this request, so nobody has to wait.
  renewToken().catch(() => undefined);
  return currentToken();
}
