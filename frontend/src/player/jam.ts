import { api, ApiError, errorMessage } from '../lib/api';
import { toast } from '../lib/toast';
import type { Jam } from '../lib/types';
import { usePlayer, type JamRemote } from './store';

const RETRY_MS = 2000;
/** Per tab, so that a second device of the same person does not start playing by itself. */
const ACTIVE_KEY = 'dulidan.jam';

/** The loop that follows the jam. Replacing it ends the one before. */
let following: object | null = null;
let request: AbortController | null = null;

const send = (action: Promise<unknown>) => {
  action.catch((error) => toast(errorMessage(error), 'error'));
};
/** Reports go out by themselves, so nobody has to hear about a failure. */
const report = (path: string, key: string) => {
  api.post(path, { entry_id: Number(key) }).catch(() => undefined);
};

const remote: JamRemote = {
  play: () => send(api.post('/jam/play')),
  pause: () => send(api.post('/jam/pause')),
  seek: (seconds) => send(api.post('/jam/seek', { position: seconds })),
  jump: (key) => send(api.post('/jam/jump', { entry_id: Number(key) })),
  add: (tracks, where) => send(api.post('/jam/entries', { track_ids: tracks.map((track) => track.id), where })),
  remove: (key) => send(api.delete(`/jam/entries/${key}`)),
  move: (key, to) => send(api.patch(`/jam/entries/${key}`, { to })),
  ready: (key) => report('/jam/ready', key),
  finished: (key) => report('/jam/finished', key),
  failed: (key) => report('/jam/failed', key),
};

function stopFollowing(): void {
  following = null;
  request?.abort();
  sessionStorage.removeItem(ACTIVE_KEY);
}

async function follow(first: Jam): Promise<void> {
  request?.abort();
  const self = (following = {});
  sessionStorage.setItem(ACTIVE_KEY, '1');
  let version = first.version;
  usePlayer.getState().applyJam(first, remote);
  while (following === self) {
    request = new AbortController();
    try {
      const jam = await api.get<Jam | undefined>(`/jam?version=${version}`, request.signal);
      if (following !== self) return;
      if (!jam) {
        stopFollowing();
        usePlayer.getState().leaveJam();
        toast('Der Jam ist zu Ende');
        return;
      }
      version = jam.version;
      usePlayer.getState().applyJam(jam, remote);
    } catch (error) {
      if (following !== self) return;
      if (error instanceof ApiError && [401, 403].includes(error.status)) return stopFollowing();
      // Woken up from the background: ask for the state right away.
      version = -1;
      if (!request.signal.aborted) await new Promise((resolve) => setTimeout(resolve, RETRY_MS));
    }
  }
}

document.addEventListener('visibilitychange', () => {
  // Phones cut connections while they sleep, without telling the page.
  if (document.visibilityState === 'visible' && following) request?.abort();
});

/** Call this from a tap. */
export async function startJam(): Promise<void> {
  const { queue, index, currentTime, playing, unlock } = usePlayer.getState();
  unlock();
  const jam = await api.post<Jam>('/jam', {
    track_ids: queue.slice(0, 1000).map((entry) => entry.track.id),
    index,
    position: currentTime,
    playing,
  });
  void follow(jam);
}

/** Call this from a tap. */
export async function joinJam(code: string): Promise<void> {
  usePlayer.getState().unlock();
  void follow(await api.post<Jam>(`/jam/join/${encodeURIComponent(code.trim())}`));
}

export async function leaveJam(): Promise<void> {
  await api.delete('/jam');
  stopFollowing();
  usePlayer.getState().leaveJam();
}

/** On signing out. The server notices the absence by itself. */
export function leaveQuietly(): void {
  if (following) stopFollowing();
}

/** After reloading the page. */
export async function resumeJam(): Promise<void> {
  if (following || !sessionStorage.getItem(ACTIVE_KEY)) return;
  const jam = await api.get<Jam | undefined>('/jam');
  if (jam) void follow(jam);
  else sessionStorage.removeItem(ACTIVE_KEY);
}
