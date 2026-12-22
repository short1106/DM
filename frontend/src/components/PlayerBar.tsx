import {
  ChevronDown,
  ListMusic,
  LoaderCircle,
  Pause,
  Play,
  Repeat,
  Repeat1,
  Shuffle,
  SkipBack,
  SkipForward,
  Volume1,
  Volume2,
  VolumeX,
} from 'lucide-react';
import { useEffect, useRef, useState, type CSSProperties, type PointerEvent } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { formatTime } from '../lib/format';
import { useCookieProblem, useDegradedSources } from '../lib/queries';
import type { Track } from '../lib/types';
import { useCurrentTrack, usePlayer } from '../player/store';
import { Cover } from './Cover';
import { openDialog } from './dialogs';
import { FavoriteButton, PreviewBadge } from './TrackRow';

/** After a mouse or touch drag the arrow keys belong to the global shortcuts again. */
const releaseFocus = (event: PointerEvent<HTMLInputElement>) => event.currentTarget.blur();

const fill = (value: number, max: number) =>
  ({ '--fill': `${max > 0 ? Math.min(100, (value / max) * 100) : 0}%` }) as CSSProperties;

function SeekBar() {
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
    <div className="flex w-full items-center gap-2 text-xs tabular-nums text-mist">
      <span className="w-10 text-right">{formatTime(value)}</span>
      <input
        type="range"
        className="slider"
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
      <span className="w-10">{formatTime(duration)}</span>
    </div>
  );
}

function PlayButton({ large = false }: { large?: boolean }) {
  const playing = usePlayer((s) => s.playing);
  const loading = usePlayer((s) => s.loading);
  const toggle = usePlayer((s) => s.toggle);
  const size = large ? 28 : 20;
  const Icon = playing ? Pause : Play;
  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={playing ? 'Pause' : 'Abspielen'}
      aria-busy={loading}
      className={`relative flex shrink-0 items-center justify-center rounded-full bg-accent text-ink hover:bg-[#ffc266] ${
        large ? 'h-16 w-16' : 'h-10 w-10'
      }`}
    >
      {loading ? (
        <LoaderCircle size={size} className="animate-spin" />
      ) : (
        <Icon size={size} fill="currentColor" strokeWidth={1.5} />
      )}
    </button>
  );
}

function Controls({ large = false }: { large?: boolean }) {
  const { next, previous, toggleShuffle, cycleRepeat } = usePlayer.getState();
  const shuffle = usePlayer((s) => s.shuffle);
  const repeat = usePlayer((s) => s.repeat);
  const RepeatIcon = repeat === 'one' ? Repeat1 : Repeat;
  const repeatLabel = { off: 'Wiederholen: aus', all: 'Wiederholen: alle', one: 'Wiederholen: dieser Titel' }[repeat];
  return (
    <div className={`flex items-center ${large ? 'justify-between' : 'gap-2'}`}>
      <button
        type="button"
        className={`icon-btn ${shuffle ? '!text-accent' : ''}`}
        onClick={toggleShuffle}
        aria-pressed={shuffle}
        aria-label="Zufallswiedergabe"
      >
        <Shuffle size={18} />
      </button>
      <button type="button" className="icon-btn" onClick={previous} aria-label="Vorheriger Titel">
        <SkipBack size={large ? 26 : 20} fill="currentColor" />
      </button>
      <PlayButton large={large} />
      <button type="button" className="icon-btn" onClick={next} aria-label="Nächster Titel">
        <SkipForward size={large ? 26 : 20} fill="currentColor" />
      </button>
      <button
        type="button"
        className={`icon-btn ${repeat !== 'off' ? '!text-accent' : ''}`}
        onClick={cycleRepeat}
        aria-label={repeatLabel}
      >
        <RepeatIcon size={18} />
      </button>
    </div>
  );
}

function VolumeControl() {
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
    <div role="alert" className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2 text-sm">
      <p className="min-w-0 flex-1 basis-60 text-alert">{error}</p>
      <button type="button" className="btn" onClick={() => openDialog({ kind: 'candidates', track })}>
        Andere Version wählen
      </button>
    </div>
  );
}

/** Says that this is not the full track, and which source is to blame. */
function PreviewNotice({ track }: { track: Track }) {
  const error = usePlayer((s) => s.error);
  const problem = useCookieProblem();
  if (!track.is_preview || error) return null;
  // With the banner in place, one short sentence is enough.
  const reason =
    problem && track.resolve_error_source === 'youtube' ? 'YouTube verlangt eine Anmeldung.' : track.resolve_error;
  return (
    <div role="status" className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2 text-sm">
      <PreviewBadge />
      <p className="min-w-0 flex-1 basis-60 text-mist">
        <span className="text-chalk">Nur Vorschau.</span> {reason}
      </p>
      <button type="button" className="btn" onClick={() => openDialog({ kind: 'candidates', track })}>
        Andere Version wählen
      </button>
    </div>
  );
}

function MiniProgress() {
  const share = usePlayer((s) => (s.duration > 0 ? s.currentTime / s.duration : 0));
  return (
    <div className="h-0.5 bg-line md:hidden" aria-hidden>
      <div className="h-full origin-left bg-accent" style={{ transform: `scaleX(${share})` }} />
    </div>
  );
}

function NowPlaying({ track, onClose }: { track: Track; onClose: () => void }) {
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
      className="m-0 h-dvh max-h-none w-screen max-w-none bg-ink p-0 text-chalk"
    >
      <div className="mx-auto flex h-full max-w-md flex-col px-6 pb-[max(1.5rem,env(safe-area-inset-bottom))] pt-[max(0.75rem,env(safe-area-inset-top))]">
        <div className="-mx-2 flex justify-between">
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Player verkleinern">
            <ChevronDown size={24} />
          </button>
          <Link to="/warteschlange" onClick={onClose} className="icon-btn" aria-label="Warteschlange anzeigen">
            <ListMusic size={20} />
          </Link>
        </div>
        <div className="flex min-h-0 flex-1 items-center justify-center py-4">
          <Cover url={track.cover_url} className="aspect-square max-h-full w-full" />
        </div>
        <div className="mb-3 flex items-center gap-2">
          <div className="min-w-0 flex-1">
            <p className="line-clamp-2 font-display text-2xl font-bold leading-tight">{track.title}</p>
            <p className="truncate text-mist">{track.artist}</p>
          </div>
          <FavoriteButton track={track} />
        </div>
        <ErrorNotice track={track} />
        <PreviewNotice track={track} />
        <SeekBar />
        <div className="my-4">
          <Controls large />
        </div>
        <VolumeControl />
      </div>
    </dialog>
  );
}

export function PlayerBar() {
  const track = useCurrentTrack();
  const [expanded, setExpanded] = useState(false);
  const { pathname } = useLocation();
  if (!track) return null;

  return (
    <section aria-label="Player" className="border-t border-line bg-panel">
      {!expanded && <ErrorNotice track={track} />}
      {!expanded && <PreviewNotice track={track} />}
      <MiniProgress />
      <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-3 py-2 md:grid-cols-[minmax(0,1fr)_minmax(0,34rem)_minmax(0,1fr)] md:px-4 md:py-3">
        <div className="flex min-w-0 items-center gap-1">
          <button
            type="button"
            onClick={() => setExpanded(true)}
            className="flex min-w-0 items-center gap-3 rounded-lg text-left"
            aria-label={`Player öffnen: ${track.title} von ${track.artist}`}
          >
            <Cover url={track.cover_url} className="h-11 w-11 md:h-14 md:w-14" />
            <span className="min-w-0">
              <span className="flex items-center gap-2">
                <span className="truncate font-medium">{track.title}</span>
                {track.is_preview && <PreviewBadge />}
              </span>
              <span className="block truncate text-sm text-mist">{track.artist}</span>
            </span>
          </button>
          <FavoriteButton track={track} className="hidden md:inline-flex" />
        </div>
        <div className="hidden flex-col items-center gap-1 md:flex">
          <Controls />
          <SeekBar />
        </div>
        <div className="flex items-center justify-end gap-1 md:hidden">
          <PlayButton />
          <button
            type="button"
            className="icon-btn"
            onClick={() => usePlayer.getState().next()}
            aria-label="Nächster Titel"
          >
            <SkipForward size={20} fill="currentColor" />
          </button>
        </div>
        <div className="hidden items-center justify-end gap-1 md:flex">
          <Link
            to="/warteschlange"
            className={`icon-btn ${pathname === '/warteschlange' ? '!text-accent' : ''}`}
            aria-label="Warteschlange anzeigen"
          >
            <ListMusic size={18} />
          </Link>
          <div className="w-36">
            <VolumeControl />
          </div>
        </div>
      </div>
      {expanded && <NowPlaying track={track} onClose={() => setExpanded(false)} />}
    </section>
  );
}
