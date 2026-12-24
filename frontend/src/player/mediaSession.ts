import { useRadio } from './radio';
import { usePlayer } from './store';

/** Mirrors the player into the OS: lock screen, notification and hardware keys. */
export function connectMediaSession(): void {
  if (!('mediaSession' in navigator)) return;
  const session = navigator.mediaSession;
  const { play, pause, next, previous, seek } = usePlayer.getState();
  const onAir = () => useRadio.getState().station !== null;

  // Not a toggle: after a phone call the system may know better than the player what is playing.
  session.setActionHandler('play', () => (onAir() ? useRadio.getState().resume() : play()));
  session.setActionHandler('pause', () => (onAir() ? useRadio.getState().pause() : pause()));
  session.setActionHandler('nexttrack', () => onAir() || next());
  session.setActionHandler('previoustrack', () => onAir() || previous());
  session.setActionHandler('seekto', ({ seekTime }) => {
    if (seekTime !== undefined && !onAir()) seek(seekTime);
  });

  const showTrack = () => {
    const { queue, index } = usePlayer.getState();
    const track = queue[index]?.track;
    session.metadata = track
      ? new MediaMetadata({
          title: track.title,
          artist: track.artist,
          album: track.album,
          artwork: track.cover_url ? [{ src: track.cover_url }] : [],
        })
      : null;
    document.title = track ? `${track.title} · ${track.artist}` : 'Dulidan Music';
  };

  useRadio.subscribe(({ station, playing }, before) => {
    if (station !== before.station) {
      if (!station) return showTrack();
      session.metadata = new MediaMetadata({
        title: station.name,
        artist: 'Radio',
        artwork: station.logo_url ? [{ src: station.logo_url }] : [],
      });
      document.title = station.name;
      // A live stream has neither a length nor a position.
      session.setPositionState?.();
    }
    if (station) session.playbackState = playing ? 'playing' : 'paused';
  });

  usePlayer.subscribe((state, before) => {
    if (onAir()) return;
    const track = state.queue[state.index]?.track;
    if (track !== before.queue[before.index]?.track) showTrack();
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
