import { freshToken, getToken, renewToken } from './session';

export const UNAUTHORIZED_EVENT = 'dulidan:unauthorized';
export const INVITE_REQUIRED_EVENT = 'dulidan:invite-required';

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string | null = null,
  ) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown, signal?: AbortSignal, retried = false): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  const token = await freshToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';

  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers,
      signal,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError('Der Server ist nicht erreichbar. Prüfe deine Verbindung.', 0);
  }

  if (response.status === 401 && token && !retried && (await renewToken())) {
    return request(method, path, body, signal, true);
  }
  if (response.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    const detail = typeof payload?.detail === 'string' ? payload.detail : null;
    if (payload?.code === 'invite_required') window.dispatchEvent(new Event(INVITE_REQUIRED_EVENT));
    throw new ApiError(
      detail ?? `Der Server hat mit Fehler ${response.status} geantwortet.`,
      response.status,
      payload?.code ?? null,
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => request<T>('GET', path, undefined, signal),
  post: <T>(path: string, body?: unknown) => request<T>('POST', path, body),
  put: <T>(path: string, body?: unknown) => request<T>('PUT', path, body),
  patch: <T>(path: string, body: unknown) => request<T>('PATCH', path, body),
  delete: <T = void>(path: string) => request<T>('DELETE', path),
};

/** Media elements cannot send headers, so the stream URL carries the token itself. */
export function streamUrl(trackId: number, position: number, version: string | null): string {
  const params = new URLSearchParams({ pos: String(position) });
  if (version) params.set('v', version);
  const token = getToken();
  if (token) params.set('access_token', token);
  return `/api/stream/${trackId}?${params}`;
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Etwas ist schiefgelaufen.';
}
