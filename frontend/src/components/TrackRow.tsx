import {
  EllipsisVertical,
  Heart,
  ListEnd,
  ListPlus,
  ListStart,
  Replace,
  Trash2,
  TriangleAlert,
} from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { formatTime } from '../lib/format';
import { toggleFavorite, useFavorites } from '../lib/queries';
import { toast } from '../lib/toast';
import type { Track } from '../lib/types';
import { usePlayer } from '../player/store';
import { Cover } from './Cover';
import { openDialog } from './dialogs';
import { Menu, MenuItem } from './Menu';

export function PreviewBadge() {
  return (
    <span
      className="shrink-0 rounded border border-accent px-1.5 text-xs font-medium tabular-nums text-accent"
      title="Nur eine Vorschau von 30 Sekunden"
    >
      30 s
    </span>
  );
}

export function FavoriteButton({ track, className = '' }: { track: Track; className?: string }) {
  const favorite = useFavorites().data?.track_ids.includes(track.id) ?? false;
  return (
    <button
      type="button"
      className={`icon-btn ${favorite ? '!text-accent' : ''} ${className}`}
      onClick={() => toggleFavorite(track)}
      aria-pressed={favorite}
      aria-label={favorite ? 'Aus Lieblingssongs entfernen' : 'Zu Lieblingssongs hinzufügen'}
    >
      <Heart size={18} fill={favorite ? 'currentColor' : 'none'} />
    </button>
  );
}

interface Props {
  track: Track;
  onPlay: () => void;
  /** Whether this very row is what is playing. Defaults to comparing the track. */
  active?: boolean;
  handle?: ReactNode;
  onRemove?: () => void;
  removeLabel?: string;
}

export function TrackRow({ track, onPlay, active, handle, onRemove, removeLabel }: Props) {
  const isCurrent = usePlayer((s) => s.queue[s.index]?.track.id === track.id);
  const playing = usePlayer((s) => s.playing);
  // The queue learns first which version really plays.
  const isPreview = usePlayer((s) => {
    const playingTrack = s.queue[s.index]?.track;
    return playingTrack?.id === track.id ? playingTrack.is_preview : track.is_preview;
  });
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const current = active ?? isCurrent;

  const run = (action: () => void) => () => {
    setAnchor(null);
    action();
  };

  return (
    <div className={`track-row flex items-center rounded-lg hover:bg-panel ${current ? 'bg-panel' : ''}`}>
      {handle}
      <button
        type="button"
        onClick={onPlay}
        aria-current={current || undefined}
        className="flex min-w-0 flex-1 items-center gap-3 rounded-lg px-2 py-2 text-left"
      >
        <span className="relative">
          <Cover url={track.cover_url} className="h-11 w-11" />
          {current && (
            <span
              className="bars absolute inset-0 flex items-end justify-center gap-[3px] rounded-md bg-ink/70 pb-3"
              data-paused={!playing}
              aria-hidden
            >
              {[0, 1, 2].map((bar) => (
                <span key={bar} className="h-5 w-[3px] rounded-sm bg-accent" />
              ))}
            </span>
          )}
        </span>
        <span className="min-w-0 flex-[3]">
          <span className={`block truncate font-medium ${current ? 'text-accent' : ''}`}>{track.title}</span>
          <span className="block truncate text-sm text-mist">{track.artist}</span>
        </span>
        <span className="hidden min-w-0 flex-[2] truncate text-sm text-mist 2xl:block">{track.album}</span>
        {isPreview && <PreviewBadge />}
        {track.resolve_state === 'failed' && (
          <TriangleAlert size={16} className="shrink-0 text-alert" aria-label="Nicht abspielbar" />
        )}
        <span className="hidden text-sm tabular-nums text-mist sm:block">{formatTime(track.duration_ms / 1000)}</span>
      </button>
      <FavoriteButton track={track} className="hidden sm:inline-flex" />
      <button
        type="button"
        className="icon-btn"
        aria-label={`Aktionen für ${track.title}`}
        aria-haspopup="menu"
        aria-expanded={anchor !== null}
        onClick={(event) => setAnchor(anchor ? null : event.currentTarget)}
      >
        <EllipsisVertical size={18} />
      </button>
      {anchor && (
        <Menu anchor={anchor} onClose={() => setAnchor(null)}>
          <MenuItem
            icon={<ListStart size={18} />}
            onSelect={run(() => {
              usePlayer.getState().playNext([track]);
              toast('Wird als Nächstes gespielt');
            })}
          >
            Als Nächstes spielen
          </MenuItem>
          <MenuItem
            icon={<ListEnd size={18} />}
            onSelect={run(() => {
              usePlayer.getState().enqueue([track]);
              toast('Zur Warteschlange hinzugefügt');
            })}
          >
            In die Warteschlange
          </MenuItem>
          <MenuItem icon={<ListPlus size={18} />} onSelect={run(() => openDialog({ kind: 'add', tracks: [track] }))}>
            Zur Playlist hinzufügen
          </MenuItem>
          <MenuItem icon={<Heart size={18} />} onSelect={run(() => toggleFavorite(track))}>
            Lieblingssong umschalten
          </MenuItem>
          <MenuItem icon={<Replace size={18} />} onSelect={run(() => openDialog({ kind: 'candidates', track }))}>
            Andere Version wählen
          </MenuItem>
          {onRemove && (
            <MenuItem icon={<Trash2 size={18} />} onSelect={run(onRemove)}>
              {removeLabel}
            </MenuItem>
          )}
        </Menu>
      )}
    </div>
  );
}

export function TrackList({ tracks }: { tracks: Track[] }) {
  const playTracks = usePlayer((s) => s.playTracks);
  return (
    <div>
      {tracks.map((track, index) => (
        <TrackRow key={`${track.id}-${index}`} track={track} onPlay={() => playTracks(tracks, index)} />
      ))}
    </div>
  );
}
