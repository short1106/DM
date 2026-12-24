import { useLive } from './live';
import { usePlayer } from './store';

/** Mirrors the player into the OS: lock screen, notification and hardware keys. */
export function connectMediaSession(): void {
  if (!('mediaSession' in navigator)) return;
  const session = navigator.mediaSession;
  const { play, pause, next, previous, seek } = usePlayer.getState();
  const live = () => useLive.getState().channel !== null;

  // Not a toggle: after a phone call the system may know better than the player what is playing.
  session.setActionHandler('play', () => (live() ? useLive.getState().resume() : play()));
  session.setActionHandler('pause', () => (live() ? useLive.getState().pause() : pause()));
  session.setActionHandler('nexttrack', () => live() || next());
  session.setActionHandler('previoustrack', () => live() || previous());
  session.setActionHandler('seekto', ({ seekTime }) => {
    if (seekTime !== undefined && !live()) seek(seekTime);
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

  useLive.subscribe(({ channel, playing }, before) => {
    if (channel !== before.channel) {
      if (!channel) return showTrack();
      session.metadata = new MediaMetadata({
        title: channel.name,
        artist: 'Radio',
        artwork: channel.logo_url ? [{ src: channel.logo_url }] : [],
      });
      document.title = channel.name;
      // A live stream has neither a length nor a position.
      session.setPositionState?.();
    }
    if (channel) session.playbackState = playing ? 'playing' : 'paused';
  });

  usePlayer.subscribe((state, before) => {
    if (live()) return;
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
