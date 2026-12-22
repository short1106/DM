import { create } from 'zustand';
import { isTokenValid, renewToken } from '../auth/session';
import { api, streamUrl } from '../lib/api';
import { keys, queryClient } from '../lib/queries';
import type { ListItem, Track } from '../lib/types';

export interface QueueEntry {
  /** Stable across reordering, tracks can be queued more than once. */
  key: string;
  track: Track;
}

export type Repeat = 'off' | 'all' | 'one';

interface PlayerState {
  queue: QueueEntry[];
  index: number;
  playing: boolean;
  loading: boolean;
  currentTime: number;
  duration: number;
  volume: number;
  shuffle: boolean;
  repeat: Repeat;
  error: string | null;
  /** Queue order from before shuffling, null while shuffle is off. */
  unshuffled: QueueEntry[] | null;

  restore: () => Promise<void>;
  playTracks: (tracks: Track[], start?: number) => void;
  playNext: (tracks: Track[]) => void;
  enqueue: (tracks: Track[]) => void;
  jumpTo: (index: number) => void;
  removeEntry: (key: string) => void;
  moveEntry: (from: number, to: number) => void;
  clear: () => void;
  play: () => void;
  pause: () => void;
  toggle: () => void;
  next: () => void;
  previous: () => void;
  seek: (seconds: number) => void;
  setVolume: (volume: number) => void;
  toggleShuffle: () => void;
  cycleRepeat: () => void;
  replaceTrack: (track: Track) => void;
  reset: () => void;
}

const PREFERENCES_KEY = 'dulidan.player';

interface Preferences {
  volume: number;
  shuffle: boolean;
  repeat: Repeat;
  index: number;
}

function loadPreferences(): Preferences {
  const defaults: Preferences = { volume: 1, shuffle: false, repeat: 'off', index: 0 };
  try {
    return { ...defaults, ...JSON.parse(localStorage.getItem(PREFERENCES_KEY) ?? '{}') };
  } catch {
    return defaults;
  }
}

const preferences = loadPreferences();
const audio = new Audio();
audio.preload = 'auto';
audio.volume = preferences.volume;

let entryCount = 0;
const toEntry = (track: Track): QueueEntry => ({ key: `q${entryCount++}`, track });

function shuffled<T>(items: T[]): T[] {
  const result = [...items];
  for (let i = result.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [result[i], result[j]] = [result[j], result[i]];
  }
  return result;
}

// --- Queue sync ----------------------------------------------------------------------------
// The server keeps the queue in play order, which is what drives prefetching. Changes are sent
// one at a time and only the latest state matters.

let syncRunning = false;
let syncWanted = false;

async function syncQueue(): Promise<void> {
  syncWanted = true;
  if (syncRunning) return;
  syncRunning = true;
  while (syncWanted) {
    syncWanted = false;
    const { queue, index, playing } = usePlayer.getState();
    try {
      await api.post('/queue', {
        mode: 'replace',
        track_ids: queue.map((entry) => entry.track.id),
        current_index: playing ? index : null,
      });
    } catch {
      // Playback does not depend on the server copy, the next change sends it again.
    }
  }
  syncRunning = false;
}

export const usePlayer = create<PlayerState>((set, get) => {
  const current = () => get().queue[get().index] as QueueEntry | undefined;

  const start = () => {
    audio.play().catch((error: DOMException) => {
      // A newer load supersedes the pending play() call, that is not a failure.
      if (error.name !== 'AbortError') set({ playing: false, loading: false });
    });
  };

  const open = (entry: QueueEntry, index: number, position = 0) => {
    const begin = () => {
      audio.src = streamUrl(entry.track.id, index, entry.track.audio_source_id);
      if (position) audio.currentTime = position;
      start();
    };
    // Phones only allow playback right after a tap, so wait for a new token only if there is no way around it.
    if (isTokenValid()) return begin();
    void renewToken()
      .catch(() => null)
      .then(() => {
        if (current()?.key === entry.key && get().playing) begin();
      });
  };

  // Phones change networks while playing, which cuts the connection in the middle of a track.
  let lostAt = 0;
  let attempts = 0;

  /** Continue where the connection broke. Returns false when that has been tried enough. */
  const reconnect = (entry: QueueEntry): boolean => {
    const { currentTime, playing, index } = get();
    if (currentTime > lostAt + 5) attempts = 0;
    if (!playing || currentTime < 1 || attempts >= 3) return false;
    lostAt = currentTime;
    set({ loading: true });
    const resume = () => {
      if (current()?.key !== entry.key || !get().playing) return;
      open(entry, index, lostAt);
    };
    // The first attempt is immediate, because phones suspend a silent page in the background.
    if (attempts++ === 0) resume();
    else window.setTimeout(resume, 3000);
    return true;
  };

  const load = (index: number) => {
    const entry = get().queue[index];
    if (!entry) return;
    set({
      index,
      playing: true,
      loading: true,
      error: null,
      currentTime: 0,
      duration: entry.track.duration_ms / 1000,
    });
    lostAt = 0;
    attempts = 0;
    // What played before must not go on while the new title is on its way.
    if (!isTokenValid()) audio.pause();
    open(entry, index);
  };

  const stop = () => {
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
    set({ playing: false, loading: false, currentTime: 0, error: null });
  };

  audio.addEventListener('playing', () => set({ playing: true, loading: false, error: null }));
  audio.addEventListener('waiting', () => set({ loading: true }));
  audio.addEventListener('canplay', () => set({ loading: false }));
  audio.addEventListener('pause', () => {
    // Changing the source also pauses, `loading` tells the two apart.
    if (!audio.ended && !get().loading) set({ playing: false });
  });
  audio.addEventListener('timeupdate', () => set({ currentTime: audio.currentTime }));
  audio.addEventListener('durationchange', () => {
    if (Number.isFinite(audio.duration)) set({ duration: audio.duration });
  });
  audio.addEventListener('loadedmetadata', () => {
    // Only now the server knows which version plays, and whether it is just a preview.
    const id = current()?.track.id;
    if (id === undefined) return;
    api
      .get<Track>(`/tracks/${id}`)
      .then((track) => {
        const swap = (entry: QueueEntry) => (entry.track.id === id ? { ...entry, track } : entry);
        set(({ queue, unshuffled }) => ({ queue: queue.map(swap), unshuffled: unshuffled && unshuffled.map(swap) }));
        if (track.is_preview) void queryClient.invalidateQueries({ queryKey: keys.sources });
      })
      // Playback goes on, only the label would be missing until the next track.
      .catch(() => undefined);
  });
  audio.addEventListener('ended', () => {
    const { repeat, index, queue } = get();
    if (repeat === 'one') {
      audio.currentTime = 0;
      start();
    } else if (index + 1 < queue.length) {
      load(index + 1);
    } else if (repeat === 'all') {
      load(0);
    } else {
      set({ playing: false, loading: false });
    }
  });
  audio.addEventListener('error', () => {
    const entry = current();
    if (!entry || !audio.hasAttribute('src')) return;
    if (reconnect(entry)) return;
    set({ playing: false, loading: false, error: 'Der Titel konnte nicht geladen werden.' });
    void queryClient.invalidateQueries({ queryKey: keys.sources });
    // Media errors carry no response body, the server keeps the reason with the track.
    api
      .get<Track>(`/tracks/${entry.track.id}`)
      .then((track) => {
        get().replaceTrack(track);
        if (current()?.key === entry.key && track.resolve_error) set({ error: track.resolve_error });
      })
      .catch((error: Error) => {
        if (current()?.key === entry.key) set({ error: error.message });
      });
  });

  return {
    queue: [],
    index: 0,
    playing: false,
    loading: false,
    currentTime: 0,
    duration: 0,
    volume: preferences.volume,
    shuffle: preferences.shuffle,
    repeat: preferences.repeat,
    error: null,
    unshuffled: null,

    restore: async () => {
      const items = await api.get<ListItem[]>('/queue');
      if (get().queue.length || !items.length) return;
      const queue = items.map((item) => toEntry(item.track));
      const index = Math.min(loadPreferences().index, queue.length - 1);
      set({
        queue,
        index,
        duration: queue[index].track.duration_ms / 1000,
        unshuffled: get().shuffle ? queue : null,
      });
    },

    playTracks: (tracks, startAt) => {
      if (!tracks.length) return;
      const entries = tracks.map(toEntry);
      if (get().shuffle) {
        const first = entries[startAt ?? Math.floor(Math.random() * entries.length)];
        const rest = shuffled(entries.filter((entry) => entry !== first));
        set({ queue: [first, ...rest], unshuffled: entries });
        load(0);
      } else {
        set({ queue: entries, unshuffled: null });
        load(startAt ?? 0);
      }
      void syncQueue();
    },

    playNext: (tracks) => {
      const { queue, index, unshuffled } = get();
      const entries = tracks.map(toEntry);
      const at = queue.length ? index + 1 : 0;
      set({
        queue: [...queue.slice(0, at), ...entries, ...queue.slice(at)],
        unshuffled: unshuffled && [...unshuffled, ...entries],
      });
      void syncQueue();
    },

    enqueue: (tracks) => {
      const { queue, unshuffled } = get();
      const entries = tracks.map(toEntry);
      set({ queue: [...queue, ...entries], unshuffled: unshuffled && [...unshuffled, ...entries] });
      void syncQueue();
    },

    jumpTo: load,

    removeEntry: (key) => {
      const { queue, index, unshuffled, playing } = get();
      const at = queue.findIndex((entry) => entry.key === key);
      if (at < 0) return;
      const rest = queue.filter((entry) => entry.key !== key);
      set({ queue: rest, unshuffled: unshuffled && unshuffled.filter((entry) => entry.key !== key) });
      if (at < index) {
        set({ index: index - 1 });
      } else if (at === index) {
        stop();
        const following = Math.min(index, Math.max(0, rest.length - 1));
        set({ index: following, duration: (rest[following]?.track.duration_ms ?? 0) / 1000 });
        if (playing && index < rest.length) load(index);
      }
      void syncQueue();
    },

    moveEntry: (from, to) => {
      const { queue, index } = get();
      const playingKey = queue[index]?.key;
      const reordered = [...queue];
      reordered.splice(to, 0, ...reordered.splice(from, 1));
      set({ queue: reordered, index: Math.max(0, reordered.findIndex((entry) => entry.key === playingKey)) });
      void syncQueue();
    },

    clear: () => {
      stop();
      set({ queue: [], index: 0, duration: 0, unshuffled: null });
      void syncQueue();
    },

    play: () => {
      if (!current()) return;
      if (audio.hasAttribute('src') && !audio.error) {
        set({ playing: true });
        start();
      } else {
        load(get().index);
      }
    },

    pause: () => {
      set({ playing: false, loading: false });
      audio.pause();
    },

    toggle: () => (get().playing ? get().pause() : get().play()),

    next: () => {
      const { index, queue, repeat } = get();
      if (index + 1 < queue.length) load(index + 1);
      else if (repeat === 'all') load(0);
    },

    previous: () => {
      const { index, queue, repeat } = get();
      if (audio.currentTime > 3 || (index === 0 && repeat !== 'all')) get().seek(0);
      else load(index > 0 ? index - 1 : queue.length - 1);
    },

    seek: (seconds) => {
      if (!audio.hasAttribute('src')) return;
      const target = Math.max(0, Math.min(seconds, get().duration));
      audio.currentTime = target;
      set({ currentTime: target });
    },

    setVolume: (volume) => {
      const value = Math.max(0, Math.min(1, volume));
      audio.volume = value;
      set({ volume: value });
    },

    toggleShuffle: () => {
      const { shuffle, queue, index, unshuffled } = get();
      const playing = queue[index];
      if (shuffle) {
        const order = unshuffled ?? queue;
        set({
          shuffle: false,
          unshuffled: null,
          queue: order,
          index: Math.max(0, order.findIndex((entry) => entry.key === playing?.key)),
        });
      } else {
        const rest = shuffled(queue.filter((entry) => entry !== playing));
        set({ shuffle: true, unshuffled: queue, queue: playing ? [playing, ...rest] : rest, index: 0 });
      }
      if (queue.length) void syncQueue();
    },

    cycleRepeat: () => {
      const order: Repeat[] = ['off', 'all', 'one'];
      set(({ repeat }) => ({ repeat: order[(order.indexOf(repeat) + 1) % order.length] }));
    },

    replaceTrack: (track) => {
      const swap = (entry: QueueEntry) => (entry.track.id === track.id ? { ...entry, track } : entry);
      const { queue, unshuffled, index, error, playing } = get();
      const isCurrent = queue[index]?.track.id === track.id;
      const versionChanged = queue[index]?.track.audio_source_id !== track.audio_source_id;
      set({ queue: queue.map(swap), unshuffled: unshuffled && unshuffled.map(swap) });
      // A newly chosen version replaces the audio that is playing or failed to load.
      if (isCurrent && versionChanged && track.resolve_state === 'manual') {
        if (playing || error) load(index);
        else stop();
      }
    },

    reset: () => {
      stop();
      set({ queue: [], index: 0, duration: 0, unshuffled: null });
    },
  };
});

usePlayer.subscribe((state, previous) => {
  const { volume, shuffle, repeat, index } = state;
  if (
    volume !== previous.volume ||
    shuffle !== previous.shuffle ||
    repeat !== previous.repeat ||
    index !== previous.index
  ) {
    localStorage.setItem(PREFERENCES_KEY, JSON.stringify({ volume, shuffle, repeat, index }));
  }
});

export const useCurrentTrack = (): Track | undefined => usePlayer((s) => s.queue[s.index]?.track);
