import { usePlayer } from './store';

/** Mirrors the player into the OS: lock screen, notification and hardware keys. */
export function connectMediaSession(): void {
  if (!('mediaSession' in navigator)) return;
  const session = navigator.mediaSession;
  const { play, pause, next, previous, seek } = usePlayer.getState();

  // Not a toggle: after a phone call the system may know better than the player what is playing.
  session.setActionHandler('play', play);
  session.setActionHandler('pause', pause);
  session.setActionHandler('nexttrack', next);
  session.setActionHandler('previoustrack', previous);
  session.setActionHandler('seekto', ({ seekTime }) => {
    if (seekTime !== undefined) seek(seekTime);
  });

  usePlayer.subscribe((state, before) => {
    const track = state.queue[state.index]?.track;
    if (track !== before.queue[before.index]?.track) {
      session.metadata = track
        ? new MediaMetadata({
            title: track.title,
            artist: track.artist,
            album: track.album,
            artwork: track.cover_url ? [{ src: track.cover_url }] : [],
          })
        : null;
      document.title = track ? `${track.title} · ${track.artist}` : 'Dulidan Music';
    }
    if (state.playing !== before.playing || track !== before.queue[before.index]?.track) {
      session.playbackState = !track ? 'none' : state.playing ? 'playing' : 'paused';
    }
    const jumped = Math.abs(state.currentTime - before.currentTime) > 1.5;
    if (state.duration > 0 && (jumped || state.duration !== before.duration || state.playing !== before.playing)) {
      session.setPositionState?.({
        duration: state.duration,
        position: Math.min(state.currentTime, state.duration),
        playbackRate: 1,
      });
    }
  });
}
