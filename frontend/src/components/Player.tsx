import {
  ChevronDown,
  ListMusic,
  LoaderCircle,
  Repeat,
  Repeat1,
  Shuffle,
  SkipBack,
  SkipForward,
  Volume1,
  Volume2,
  VolumeX,
} from 'lucide-react';
import { useEffect, useRef, useState, type CSSProperties, type PointerEvent, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { formatTime } from '../lib/format';
import { lessMotion } from '../lib/motion';
import { useDegradedSources } from '../lib/queries';
import type { Track } from '../lib/types';
import { useCurrentTrack, usePlayer } from '../player/store';
import { Cover } from './Cover';
import { openDialog } from './dialogs';
import { LyricsButton, LyricsView, useLyricsOpen } from './Lyrics';
import { Mark } from './Logo';
import { FavoriteButton } from './TrackRow';
import { Vinyl } from './Vinyl';

/** After a mouse or touch drag the arrow keys belong to the global shortcuts again. */
const releaseFocus = (event: PointerEvent<HTMLInputElement>) => event.currentTarget.blur();

const fill = (value: number, max: number) =>
  ({ '--fill': `${max > 0 ? Math.min(100, (value / max) * 100) : 0}%` }) as CSSProperties;

/** In a jam that only the host controls. */
const useLocked = () => usePlayer((s) => s.jam !== null && !s.jam.can_control);

function SeekBar() {
  const locked = useLocked();
  const currentTime = usePlayer((s) => s.currentTime);
  const duration = usePlayer((s) => s.duration);
  const seek = usePlayer((s) => s.seek);
  // While dragging only the handle moves, the seek happens on release.
  const [dragged, setDragged] = useState<number | null>(null);
  const dragging = useRef(false);
  const value = dragged ?? currentTime;

  const release = (event: PointerEvent<HTMLInputElement>) => {
    releaseFocus(event);
    dragging.current = false;
    if (dragged !== null) seek(dragged);
    setDragged(null);
  };

  return (
    <div className="w-full text-sm font-medium tabular-nums text-mist">
      <input
        type="range"
        className="slider block"
        disabled={locked}
        min={0}
        max={duration || 1}
        step={1}
        value={Math.min(value, duration || 1)}
        style={fill(value, duration)}
        aria-label="Position im Titel"
        aria-valuetext={`${formatTime(value)} von ${formatTime(duration)}`}
        onPointerDown={() => (dragging.current = true)}
        onPointerUp={release}
        onPointerCancel={release}
        onChange={(event) => {
          const next = Number(event.target.value);
          if (dragging.current) setDragged(next);
          else seek(next);
        }}
      />
      <div className="flex justify-between">
        <span>{formatTime(value)}</span>
        <span>{formatTime(duration)}</span>
      </div>
    </div>
  );
}

function useToggle() {
  const playing = usePlayer((s) => s.playing);
  const loading = usePlayer((s) => s.loading);
  const empty = usePlayer((s) => s.queue.length === 0);
  return {
    playing,
    loading,
    props: {
      type: 'button' as const,
      onClick: usePlayer.getState().toggle,
      disabled: empty,
      'aria-label': playing ? 'Pause' : 'Abspielen',
      'aria-busy': loading,
    },
  };
}

function PlayButton({ className = 'h-[72px] w-[72px]' }: { className?: string }) {
  const { playing, loading, props } = useToggle();
  return (
    <button
      {...props}
      className={`flex shrink-0 items-center justify-center rounded-full bg-accent text-ink transition duration-150 hover:bg-glow active:scale-90 disabled:pointer-events-none disabled:opacity-50 ${className}`}
    >
      {loading ? (
        <LoaderCircle className="h-1/2 w-1/2 animate-spin" aria-hidden />
      ) : (
        <Mark plain bars={playing} className={`w-1/2 ${playing ? '' : 'ml-[8%]'}`} />
      )}
    </button>
  );
}

/** Colours the player like the cover. An image needs no permission of its server for that. */
function Backdrop({ url }: { url: string | null | undefined }) {
  if (!url) return null;
  return (
    <div aria-hidden className="absolute inset-0 -z-10 overflow-hidden">
      <img
        key={url}
        src={url}
        alt=""
        className="backdrop absolute -left-1/4 -top-1/4 h-[150%] w-[150%] max-w-none object-cover"
        onError={(event) => (event.currentTarget.hidden = true)}
      />
    </div>
  );
}

function SkipButton({ direction }: { direction: 'previous' | 'next' }) {
  const locked = useLocked();
  const empty = usePlayer((s) => s.queue.length === 0);
  const Icon = direction === 'next' ? SkipForward : SkipBack;
  return (
    <button
      type="button"
      className="icon-btn !h-11 !w-11 !text-chalk"
      onClick={() => usePlayer.getState()[direction]()}
      disabled={empty || locked}
      aria-label={direction === 'next' ? 'Nächster Titel' : 'Vorheriger Titel'}
    >
      <Icon size={26} fill="currentColor" />
    </button>
  );
}

/** `children` is the start button between the two skip buttons. */
function Controls({ children }: { children?: ReactNode }) {
  const { toggleShuffle, cycleRepeat } = usePlayer.getState();
  const shuffle = usePlayer((s) => s.shuffle);
  const repeat = usePlayer((s) => s.repeat);
  // The order of a shared queue is what everybody sees.
  const inJam = usePlayer((s) => s.jam !== null);
  const RepeatIcon = repeat === 'one' ? Repeat1 : Repeat;
  const repeatLabel = { off: 'Wiederholen: aus', all: 'Wiederholen: alle', one: 'Wiederholen: dieser Titel' }[repeat];
  const option = (active: boolean) => `icon-btn !h-11 !w-11 ${active ? 'bg-white/15 !text-chalk' : ''}`;
  return (
    <div className="flex items-center justify-between gap-1">
      <button
        type="button"
        className={option(shuffle)}
        onClick={toggleShuffle}
        disabled={inJam}
        aria-pressed={shuffle}
        aria-label="Zufallswiedergabe"
      >
        <Shuffle size={20} />
      </button>
      <SkipButton direction="previous" />
      {children}
      <SkipButton direction="next" />
      <button
        type="button"
        className={option(repeat !== 'off')}
        onClick={cycleRepeat}
        disabled={inJam}
        aria-label={repeatLabel}
      >
        <RepeatIcon size={20} />
      </button>
    </div>
  );
}

export function VolumeControl() {
  const volume = usePlayer((s) => s.volume);
  const setVolume = usePlayer((s) => s.setVolume);
  const beforeMute = useRef(1);
  const Icon = volume === 0 ? VolumeX : volume < 0.5 ? Volume1 : Volume2;
  const toggleMute = () => {
    if (volume > 0) beforeMute.current = volume;
    setVolume(volume > 0 ? 0 : beforeMute.current);
  };
  return (
    <div className="flex w-full items-center">
      <button
        type="button"
        className="icon-btn"
        onClick={toggleMute}
        aria-label={volume > 0 ? 'Stummschalten' : 'Ton einschalten'}
      >
        <Icon size={18} />
      </button>
      <input
        type="range"
        className="slider"
        min={0}
        max={1}
        step={0.01}
        value={volume}
        style={fill(volume, 1)}
        aria-label="Lautstärke"
        aria-valuetext={`${Math.round(volume * 100)} Prozent`}
        onPointerUp={releaseFocus}
        onChange={(event) => setVolume(Number(event.target.value))}
      />
    </div>
  );
}

function ErrorNotice({ track }: { track: Track }) {
  const error = usePlayer((s) => s.error);
  const degraded = useDegradedSources();
  // The banner already explains failures of a source that is down for everyone.
  if (!error || degraded.some((source) => source.name === track.resolve_error_source)) return null;
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2 text-sm"
    >
      <p className="min-w-0 flex-1 basis-60 text-alert">{error}</p>
      <button type="button" className="btn" onClick={() => openDialog({ kind: 'candidates', track })}>
        Andere Version wählen
      </button>
    </div>
  );
}

function UpNext() {
  const locked = useLocked();
  const queue = usePlayer((s) => s.queue);
  const index = usePlayer((s) => s.index);
  const upcoming = queue.slice(index + 1, index + 4);
  if (!upcoming.length) return null;
  return (
    <div className="border-t border-white/15 pt-4">
      <div className="mb-1 flex items-center justify-between">
        <h2 className="text-sm font-bold">Danach</h2>
        <Link to="/warteschlange" className="text-sm text-mist hover:text-chalk">
          Alle anzeigen
        </Link>
      </div>
      {upcoming.map(({ key, track }, offset) => (
        <button
          key={key}
          type="button"
          onClick={() => usePlayer.getState().jumpTo(index + 1 + offset)}
          disabled={locked}
          className="-mx-2 flex w-[calc(100%+1rem)] items-center gap-3 rounded-lg px-2 py-1.5 text-left hover:bg-white/5"
        >
          <Cover url={track.cover_url} className="h-10 w-10" />
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-semibold">{track.title}</span>
            <span className="block truncate text-sm text-mist">{track.artist}</span>
          </span>
          <span className="text-sm tabular-nums text-mist">{formatTime(track.duration_ms / 1000)}</span>
        </button>
      ))}
    </div>
  );
}

/** Always visible next to the page on wide screens. */
export function PlayerPanel() {
  const track = useCurrentTrack();
  const lyrics = useLyricsOpen();
  return (
    <section aria-label="Player" className="relative isolate w-[clamp(300px,30vw,428px)] shrink-0 bg-deep">
      <Backdrop url={track?.cover_url} />
      <div className="flex h-full flex-col gap-4 overflow-y-auto px-[clamp(20px,2vw,28px)] py-7">
        <div className="flex items-start gap-2">
          <div key={track?.id} className="title-in min-h-16 min-w-0 flex-1">
            <p className="line-clamp-2 break-words font-display text-3xl font-extrabold leading-none tracking-tight xl:text-4xl">
              {track?.title ?? 'Noch nichts ausgewählt'}
            </p>
            <p className="mt-1.5 truncate text-lg font-medium text-mist">
              {track?.artist ?? 'Starte einen Titel oder eine Playlist.'}
            </p>
          </div>
          {track && <LyricsButton />}
          {track && <FavoriteButton track={track} />}
        </div>
        {track && lyrics ? (
          <LyricsView track={track} className="h-[42vh] shrink-0" />
        ) : (
          <Vinyl url={track?.cover_url} className="w-full max-w-[min(372px,42vh)] self-center" />
        )}
        <SeekBar />
        <Controls>
          <PlayButton />
        </Controls>
        <VolumeControl />
        {track && (
          <div className="-mx-4 empty:hidden [&>*]:border-0">
            <ErrorNotice track={track} />
          </div>
        )}
        <UpNext />
      </div>
    </section>
  );
}

function NowPlaying({ track, onClose: closed }: { track: Track; onClose: () => void }) {
  const [closing, setClosing] = useState(false);
  const lyrics = useLyricsOpen();
  const onClose = () => (lessMotion() ? closed() : setClosing(true));
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label="Aktueller Titel"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      data-closing={closing}
      onAnimationEnd={(event) => {
        if (closing && event.target === ref.current) closed();
      }}
      className="sheet m-0 h-dvh max-h-none w-screen max-w-none bg-deep p-0 text-chalk"
    >
      <div className="relative isolate">
        <Backdrop url={track.cover_url} />
        <div className="mx-auto flex min-h-dvh max-w-md flex-col px-7 pb-[max(1.5rem,env(safe-area-inset-bottom))] pt-[max(0.75rem,env(safe-area-inset-top))]">
          <div className="-mx-2 flex justify-between">
            <button type="button" className="icon-btn !h-11 !w-11" onClick={onClose} aria-label="Player verkleinern">
              <ChevronDown size={26} />
            </button>
            <div className="flex gap-1">
              <LyricsButton className="!h-11 !w-11" />
              <Link
                to="/warteschlange"
                onClick={closed}
                className="icon-btn !h-11 !w-11"
                aria-label="Warteschlange anzeigen"
              >
                <ListMusic size={24} />
              </Link>
            </div>
          </div>
          <div className="flex flex-1 items-center justify-center py-5">
            {lyrics ? (
              <LyricsView track={track} className="h-[46dvh]" />
            ) : (
              <Vinyl url={track.cover_url} className="w-[min(100%,42dvh)]" />
            )}
          </div>
          <div className="mb-4 flex items-center gap-4">
            <div className="min-w-0 flex-1">
              <p className="line-clamp-2 break-words font-display text-3xl font-extrabold leading-none tracking-tight">
                {track.title}
              </p>
              <p className="mt-1.5 truncate text-mist">{track.artist}</p>
            </div>
            <FavoriteButton track={track} />
          </div>
          <ErrorNotice track={track} />
          <SeekBar />
          <div className="-mx-2 my-4">
            <Controls>
              <PlayButton />
            </Controls>
          </div>
          <VolumeControl />
        </div>
      </div>
    </dialog>
  );
}

/** Below the page on phones and tablets: a small record that rises over the list. */
export function PlayerDock() {
  const track = useCurrentTrack();
  const [expanded, setExpanded] = useState(false);
  if (!track) return null;

  return (
    <section aria-label="Player" className="bg-ink">
      {!expanded && (
        <div className="border-t border-line pb-9 empty:hidden">
          <ErrorNotice track={track} />
        </div>
      )}
      <div className="flex h-[76px] items-center gap-3 pl-4 pr-2">
        <button
          type="button"
          onClick={() => setExpanded(true)}
          className="flex min-w-0 flex-1 items-center gap-3 self-stretch rounded-lg text-left"
          aria-label={`Player öffnen: ${track.title} von ${track.artist}`}
        >
          <Vinyl url={track.cover_url} className="z-10 -mt-7 h-24 w-24 ring-[5px] ring-ink" />
          <span className="min-w-0 flex-1">
            <span className="block truncate font-display text-lg font-bold leading-tight">{track.title}</span>
            <span className="block truncate text-sm text-mist">{track.artist}</span>
          </span>
        </button>
        <div className="hidden md:block">
          <Controls>
            <PlayButton className="h-16 w-16" />
          </Controls>
        </div>
        <div className="flex items-center gap-1 md:hidden">
          <PlayButton className="h-12 w-12" />
          <SkipButton direction="next" />
        </div>
      </div>
      {expanded && <NowPlaying track={track} onClose={() => setExpanded(false)} />}
    </section>
  );
}
