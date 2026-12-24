import { create } from 'zustand';
import { toast } from '../lib/toast';
import type { Channel } from '../lib/types';
import { usePlayer } from './store';
import { openStreams } from './stream';

interface LiveState {
  /** The radio station in the player. TV plays on its page and only announces itself here. */
  channel: Channel | null;
  playing: boolean;
  loading: boolean;
  error: string | null;
  watching: boolean;

  /** Pauses music. Does nothing during a jam, whose music belongs to everybody. */
  play: (channel: Channel) => void;
  resume: () => void;
  pause: () => void;
  toggle: () => void;
  stop: () => void;
  /** Announce TV. Returns false when a jam is in the way. */
  watch: (watching: boolean) => boolean;
}

const MAX_RECONNECTS = 5;
const RECONNECT_MS = 3000;

const audio = new Audio();
audio.volume = usePlayer.getState().volume;

/** Music and live channels share the loudspeaker. */
function silenceMusic(): boolean {
  if (usePlayer.getState().jam) {
    toast('Im Jam hört ihr gemeinsam. Verlasse ihn für Radio und TV.', 'error');
    return false;
  }
  if (usePlayer.getState().playing) usePlayer.getState().pause();
  return true;
}

export const useLive = create<LiveState>((set, get) => {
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

  const tune = (channel: Channel) => {
    hangUp();
    set({ playing: true, loading: true, error: null });
    close = openStreams(audio, channel.streams, channel.hls, {
      onFailed: () => {
        if (heard && reconnects++ < MAX_RECONNECTS) {
          timer = window.setTimeout(() => tune(channel), RECONNECT_MS);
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
    const { channel, playing } = get();
    if (channel && playing) tune(channel);
  });
  audio.addEventListener('pause', () => {
    // By the system, for example when headphones are unplugged.
    if (close && !audio.ended && !get().loading) get().pause();
  });

  return {
    channel: null,
    playing: false,
    loading: false,
    error: null,
    watching: false,

    play: (channel) => {
      if (!silenceMusic()) return;
      heard = false;
      reconnects = 0;
      set({ channel });
      tune(channel);
    },
    resume: () => {
      const { channel } = get();
      if (channel && silenceMusic()) tune(channel);
    },
    // Ends the connection, going on later means what is on air then.
    pause: () => {
      hangUp();
      set({ playing: false, loading: false });
    },
    toggle: () => (get().playing ? get().pause() : get().resume()),
    stop: () => {
      hangUp();
      set({ channel: null, playing: false, loading: false, error: null });
    },
    watch: (watching) => {
      if (watching) {
        if (!silenceMusic()) return false;
        get().stop();
      }
      set({ watching });
      return true;
    },
  };
});

usePlayer.subscribe((state, before) => {
  audio.volume = state.volume;
  if (!state.playing || before.playing) return;
  const live = useLive.getState();
  if (live.channel) live.stop();
  if (live.watching) live.watch(false);
});
