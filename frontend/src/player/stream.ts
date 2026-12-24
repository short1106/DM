import type Hls from 'hls.js';

/** Safari plays HLS itself, and unlike a script it does not need permission from the broadcaster. */
const isSafari = /^((?!chrome|chromium|android|crios|fxios).)*safari/i.test(navigator.userAgent);

/**
 * Plays the first stream that works and moves on to the next when one fails.
 * Returns a function that ends it.
 */
export function openStreams(
  media: HTMLMediaElement,
  streams: string[],
  hls: boolean,
  { onFailed, onBlocked }: { onFailed: () => void; onBlocked: () => void },
): () => void {
  const secure = window.location.protocol === 'https:';
  const playable = streams.filter((url) => !secure || url.startsWith('https:'));
  let ended = false;
  let current = -1;
  let player: Hls | null = null;

  const start = (attempt: number) =>
    media.play().catch((error: DOMException) => {
      if (ended || attempt !== current || error.name === 'AbortError') return;
      if (error.name === 'NotAllowedError') onBlocked();
    });

  const next = () => {
    if (ended) return;
    player?.destroy();
    player = null;
    const attempt = ++current;
    const url = playable[attempt];
    if (!url) return onFailed();
    if (!hls || isSafari) {
      media.src = url;
      void start(attempt);
      return;
    }
    import('hls.js')
      .then(({ default: Player }) => {
        if (ended || attempt !== current) return;
        if (!Player.isSupported()) {
          media.src = url;
          void start(attempt);
          return;
        }
        player = new Player({ liveDurationInfinity: true });
        player.on(Player.Events.ERROR, (_event, data) => {
          if (data.fatal) next();
        });
        player.loadSource(url);
        player.attachMedia(media);
        void start(attempt);
      })
      .catch(() => !ended && onFailed());
  };

  const onError = () => {
    // hls.js reports its own errors.
    if (!player && media.hasAttribute('src')) next();
  };
  media.addEventListener('error', onError);
  next();

  return () => {
    ended = true;
    media.removeEventListener('error', onError);
    player?.destroy();
    media.pause();
    media.removeAttribute('src');
    media.load();
  };
}
