import { create } from 'zustand';
import { toast } from '../lib/toast';
import type { Station } from '../lib/types';
import { usePlayer } from './store';
import { openStreams } from './stream';

interface RadioState {
  /** The station in the player, in place of music. */
  station: Station | null;
  playing: boolean;
  loading: boolean;
  error: string | null;

  /** Pauses music. Does nothing during a jam, whose music belongs to everybody. */
  play: (station: Station) => void;
  resume: () => void;
  pause: () => void;
  toggle: () => void;
  stop: () => void;
}

const MAX_RECONNECTS = 5;
const RECONNECT_MS = 3000;

const audio = new Audio();
audio.volume = usePlayer.getState().volume;

/** Music and radio share the loudspeaker. */
function silenceMusic(): boolean {
  if (usePlayer.getState().jam) {
    toast('Im Jam hört ihr gemeinsam. Verlasse ihn fürs Radio.', 'error');
    return false;
  }
  if (usePlayer.getState().playing) usePlayer.getState().pause();
  return true;
}

export const useRadio = create<RadioState>((set, get) => {
  let close: (() => void) | null = null;
  let timer = 0;
  let reconnects = 0;
  // Whether this station has been heard, a break is then worth another try.
  let heard = false;

  const hangUp = () => {
    window.clearTimeout(timer);
    close?.();
    close = null;
  };

  const tune = (station: Station) => {
    hangUp();
    set({ playing: true, loading: true, error: null });
    close = openStreams(audio, station.streams, station.hls, {
      onFailed: () => {
        if (heard && reconnects++ < MAX_RECONNECTS) {
          timer = window.setTimeout(() => tune(station), RECONNECT_MS);
          return;
        }
        hangUp();
        set({ playing: false, loading: false, error: 'Der Sender ist gerade nicht erreichbar.' });
      },
      onBlocked: () => {
        hangUp();
        set({ playing: false, loading: false });
      },
    });
  };

  audio.addEventListener('playing', () => {
    heard = true;
    reconnects = 0;
    set({ playing: true, loading: false, error: null });
  });
  audio.addEventListener('waiting', () => set({ loading: true }));
  audio.addEventListener('ended', () => {
    // Live streams do not end, so the connection broke.
    const { station, playing } = get();
    if (station && playing) tune(station);
  });
  audio.addEventListener('pause', () => {
    // By the system, for example when headphones are unplugged.
    if (close && !audio.ended && !get().loading) get().pause();
  });

  return {
    station: null,
    playing: false,
    loading: false,
    error: null,

    play: (station) => {
      if (!silenceMusic()) return;
      heard = false;
      reconnects = 0;
      set({ station });
      tune(station);
    },
    resume: () => {
      const { station } = get();
      if (station && silenceMusic()) tune(station);
    },
    // Ends the connection, going on later means what is on air then.
    pause: () => {
      hangUp();
      set({ playing: false, loading: false });
    },
    toggle: () => (get().playing ? get().pause() : get().resume()),
    stop: () => {
      hangUp();
      set({ station: null, playing: false, loading: false, error: null });
    },
  };
});

usePlayer.subscribe((state, before) => {
  audio.volume = state.volume;
  if (!state.playing || before.playing) return;
  if (useRadio.getState().station) useRadio.getState().stop();
});
