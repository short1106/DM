import { create } from 'zustand';
import { isTokenValid, renewToken } from '../auth/session';
import { api, streamUrl } from '../lib/api';
import { keys, queryClient } from '../lib/queries';
import { toast } from '../lib/toast';
import type { Jam, ListItem, Track } from '../lib/types';

export interface QueueEntry {
  /** Stable across reordering, tracks can be queued more than once. */
  key: string;
  track: Track;
}

/** How the player talks to the jam it takes part in, see `jam.ts`. */
export interface JamRemote {
  play: () => void;
  pause: () => void;
  seek: (seconds: number) => void;
  jump: (key: string) => void;
  add: (tracks: Track[], where: 'end' | 'next' | 'now') => void;
  remove: (key: string) => void;
  move: (key: string, to: number) => void;
  ready: (key: string) => void;
  finished: (key: string) => void;
  failed: (key: string) => void;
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
  /** Set while listening together. The queue then mirrors the one of the server. */
  jam: Jam | null;
  remote: JamRemote | null;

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
  applyJam: (jam: Jam, remote: JamRemote) => void;
  leaveJam: () => void;
  /** Has to be called from a tap, phones allow sound later on only then. */
  unlock: () => void;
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

// 0.05 seconds of silence.
const SILENCE = `data:audio/wav;base64,UklGRrQBAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YZABAACA${'gICA'.repeat(133)}`;
/** How many unavailable tracks in a row are skipped before giving up. */
const MAX_SKIPS = 5;
/** Devices in a jam may be apart by this many seconds before one of them jumps. */
const MAX_DRIFT = 0.8;
const DRIFT_CHECK_MS = 4000;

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
      if (error.name === 'AbortError') return;
      // Without a tap on this page, the browser refuses. The play button then joins in.
      if (error.name === 'NotAllowedError') pausedHere = true;
      set({ playing: false, loading: false });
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

  // --- Jam ---------------------------------------------------------------------------------
  // The server owns the clock. `receivedAt` is when its position was true.

  let receivedAt = 0;
  let checkedAt = 0;
  // Stopped on this device only, for example by a phone call or by a guest without controls.
  let pausedHere = false;
  let unlocking = false;

  const jamPosition = (jam: Jam) =>
    jam.position + (jam.playing && jam.started ? (Date.now() - receivedAt) / 1000 : 0);

  /** Jump to where the others are, if this device is too far off. */
  const align = (jam: Jam, tolerance = MAX_DRIFT) => {
    if (audio.readyState < 1) return;
    const target = jamPosition(jam);
    if (Number.isFinite(audio.duration) && target > audio.duration - 0.5) return;
    if (Math.abs(audio.currentTime - target) <= tolerance) return;
    checkedAt = Date.now();
    audio.currentTime = target;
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

  // Tracks that nobody asked for by hand are skipped if they are not available.
  let automatic = false;
  let skipped = 0;

  const load = (index: number, isAutomatic = false) => {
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
    automatic = isAutomatic;
    if (!isAutomatic) skipped = 0;
    pausedHere = false;
    unlocking = false;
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

  audio.addEventListener('playing', () => {
    if (unlocking) return;
    skipped = 0;
    set({ playing: true, loading: false, error: null });
    const { jam, remote } = get();
    const entry = current();
    if (!jam?.playing || !entry) return;
    if (jam.started) align(jam);
    else remote?.ready(entry.key);
  });
  audio.addEventListener('waiting', () => set({ loading: true }));
  audio.addEventListener('canplay', () => set({ loading: false }));
  audio.addEventListener('pause', () => {
    // Changing the source also pauses, `loading` tells the two apart.
    if (unlocking || audio.ended || get().loading) return;
    if (get().jam?.playing) pausedHere = true;
    set({ playing: false });
  });
  audio.addEventListener('timeupdate', () => {
    if (unlocking) return;
    set({ currentTime: audio.currentTime });
    const { jam, playing } = get();
    if (!jam?.playing || !jam.started || !playing || audio.seeking || Date.now() - checkedAt < DRIFT_CHECK_MS) return;
    checkedAt = Date.now();
    align(jam);
  });
  audio.addEventListener('durationchange', () => {
    if (!unlocking && Number.isFinite(audio.duration)) set({ duration: audio.duration });
  });
  audio.addEventListener('loadedmetadata', () => {
    const { jam } = get();
    if (unlocking) return;
    if (jam) align(jam);
    // Only now the server knows which version plays.
    const id = current()?.track.id;
    if (id === undefined) return;
    api
      .get<Track>(`/tracks/${id}`)
      .then((track) => {
        const swap = (entry: QueueEntry) => (entry.track.id === id ? { ...entry, track } : entry);
        set(({ queue, unshuffled }) => ({ queue: queue.map(swap), unshuffled: unshuffled && unshuffled.map(swap) }));
      })
      // Playback goes on, only the label would be missing until the next track.
      .catch(() => undefined);
  });
  audio.addEventListener('ended', () => {
    if (unlocking) return;
    const { repeat, index, queue, remote } = get();
    if (remote) {
      set({ loading: true });
      remote.finished(queue[index].key);
    } else if (repeat === 'one') {
      audio.currentTime = 0;
      start();
    } else if (index + 1 < queue.length) {
      load(index + 1, true);
    } else if (repeat === 'all') {
      load(0, true);
    } else {
      set({ playing: false, loading: false });
    }
  });
  audio.addEventListener('error', () => {
    const entry = current();
    if (unlocking || !entry || !audio.hasAttribute('src')) return;
    if (reconnect(entry)) return;
    set({ playing: false, loading: false, error: 'Der Titel konnte nicht geladen werden.' });
    void queryClient.invalidateQueries({ queryKey: keys.sources });
    // Media errors carry no response body, the server keeps the reason with the track.
    api
      .get<Track>(`/tracks/${entry.track.id}`)
      .then((track) => {
        get().replaceTrack(track);
        if (current()?.key !== entry.key) return;
        if (track.resolve_error) set({ error: track.resolve_error });
        const { index, queue, remote } = get();
        if (track.resolve_state !== 'failed') return;
        if (remote) {
          remote.failed(entry.key);
        } else if (automatic && index + 1 < queue.length && skipped < MAX_SKIPS) {
          skipped++;
          toast(`„${track.title}“ ist gerade nicht verfügbar und wird übersprungen.`, 'error');
          load(index + 1, true);
        }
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
    jam: null,
    remote: null,

    restore: async () => {
      const items = await api.get<ListItem[]>('/queue');
      if (get().jam || get().queue.length || !items.length) return;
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
      const { jam, remote } = get();
      if (jam && remote) {
        // A tapped track joins the queue alone, a whole playlist comes as a whole.
        const chosen = startAt === undefined ? tracks : [tracks[startAt]];
        remote.add(chosen, jam.can_control ? 'now' : 'end');
        if (!jam.can_control) toast('Zum Jam hinzugefügt');
        return;
      }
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
      if (get().remote) return get().remote?.add(tracks, 'next');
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
      if (get().remote) return get().remote?.add(tracks, 'end');
      const { queue, unshuffled } = get();
      const entries = tracks.map(toEntry);
      set({ queue: [...queue, ...entries], unshuffled: unshuffled && [...unshuffled, ...entries] });
      void syncQueue();
    },

    jumpTo: (index) => {
      const { queue, remote } = get();
      if (remote) remote.jump(queue[index].key);
      else load(index);
    },

    removeEntry: (key) => {
      if (get().remote) return get().remote?.remove(key);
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
      const { remote } = get();
      if (remote) remote.move(reordered[to].key, to);
      else void syncQueue();
    },

    clear: () => {
      stop();
      set({ queue: [], index: 0, duration: 0, unshuffled: null });
      void syncQueue();
    },

    play: () => {
      const { jam, remote } = get();
      const entry = current();
      if (!entry) return;
      if (jam && remote) {
        pausedHere = false;
        if (!jam.playing) {
          if (jam.can_control) remote.play();
          else toast('Die Wiedergabe steuert, wer den Jam gestartet hat.');
          return;
        }
        if (!audio.hasAttribute('src') || audio.error) return load(get().index);
        align(jam);
      }
      if (audio.hasAttribute('src') && !audio.error) {
        set({ playing: true });
        start();
      } else {
        load(get().index);
      }
    },

    pause: () => {
      const { jam, remote } = get();
      if (jam?.can_control) return remote?.pause();
      if (jam) pausedHere = true;
      set({ playing: false, loading: false });
      audio.pause();
    },

    toggle: () => (get().playing ? get().pause() : get().play()),

    next: () => {
      const { index, queue, repeat, remote } = get();
      if (remote) {
        if (index + 1 < queue.length) remote.jump(queue[index + 1].key);
      } else if (index + 1 < queue.length) load(index + 1, true);
      else if (repeat === 'all') load(0, true);
    },

    previous: () => {
      const { index, queue, repeat, remote } = get();
      if (remote) {
        if (audio.currentTime > 3 || index === 0) remote.seek(0);
        else remote.jump(queue[index - 1].key);
      } else if (audio.currentTime > 3 || (index === 0 && repeat !== 'all')) get().seek(0);
      else load(index > 0 ? index - 1 : queue.length - 1);
    },

    seek: (seconds) => {
      if (!audio.hasAttribute('src')) return;
      const target = Math.max(0, Math.min(seconds, get().duration));
      const { jam, remote } = get();
      if (jam && !jam.can_control) return;
      remote?.seek(target);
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
      set({ queue: [], index: 0, duration: 0, unshuffled: null, jam: null, remote: null });
    },

    applyJam: (jam, remote) => {
      const before = get();
      const playingEntry = current();
      const queue = jam.entries.map(({ id, track }) => ({ key: String(id), track }));
      const entry = queue[jam.index] as QueueEntry | undefined;
      const hasAudio = audio.hasAttribute('src') && !audio.error && !unlocking;
      // Whoever starts a jam keeps on playing without an interruption.
      const same =
        hasAudio && (before.jam ? playingEntry?.key === entry?.key : playingEntry?.track.id === entry?.track.id);
      receivedAt = Date.now();
      if (!before.jam) pausedHere = false;
      set({ jam, remote, queue, index: jam.index, unshuffled: null });
      if (!entry) return stop();
      if (jam.playing && !pausedHere) {
        if (!same) return load(jam.index);
        align(jam);
        if (audio.paused) {
          set({ playing: true, loading: true });
          start();
        } else if (!jam.started) {
          remote.ready(entry.key);
        }
        return;
      }
      if (!jam.playing) {
        audio.pause();
        pausedHere = false;
      }
      if (!same) {
        // Loaded by the next press of the play button.
        stop();
        set({ duration: entry.track.duration_ms / 1000, currentTime: jamPosition(jam) });
      } else {
        set({ playing: false, loading: false });
        align(jam, 0.1);
      }
    },

    leaveJam: () => {
      get().reset();
      // Back to the own queue, which was left alone in the meantime.
      get().restore().catch(() => undefined);
    },

    unlock: () => {
      if (audio.hasAttribute('src')) return;
      unlocking = true;
      audio.src = SILENCE;
      audio.play().catch(() => undefined);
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
    // In a jam the index belongs to the shared queue.
    const own = state.jam ? loadPreferences().index : index;
    localStorage.setItem(PREFERENCES_KEY, JSON.stringify({ volume, shuffle, repeat, index: own }));
  }
});

/** The exact position, for what moves with the music. `currentTime` changes only a few times a second. */
export const audioTime = (): number => audio.currentTime;

export const useCurrentTrack = (): Track | undefined => usePlayer((s) => s.queue[s.index]?.track);
