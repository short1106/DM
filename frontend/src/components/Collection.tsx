import { ListEnd, ListPlus, Shuffle } from 'lucide-react';
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { toast } from '../lib/toast';
import type { Album, Artist, Track } from '../lib/types';
import { usePlayer } from '../player/store';
import { Cover } from './Cover';
import { openDialog } from './dialogs';
import { Mark } from './Logo';

interface HeaderProps {
  title: string;
  cover: string | null;
  round?: boolean;
  tracks: Track[];
  /** Hides "add to playlist" where the tracks already are one. */
  isPlaylist?: boolean;
  children?: ReactNode;
  actions?: ReactNode;
}

/** On wide screens the record next to it is the one large picture, so the cover stays small. */
export function CollectionHeader({ title, cover, round, tracks, isPlaylist, children, actions }: HeaderProps) {
  const playShuffled = () => {
    const player = usePlayer.getState();
    if (!player.shuffle) player.toggleShuffle();
    player.playTracks(tracks);
  };
  return (
    <header className="mb-6 flex flex-col gap-5 sm:flex-row sm:items-end lg:items-center">
      <Cover url={cover} round={round} className="h-36 w-36 sm:h-48 sm:w-48 lg:h-32 lg:w-32" />
      <div className="min-w-0 flex-1">
        <h1 className="hyphens-auto break-words text-4xl font-extrabold leading-none tracking-tight sm:text-5xl lg:text-4xl xl:text-6xl">{title}</h1>
        <div className="mt-2 text-mist">{children}</div>
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="btn btn-play min-h-12 px-6 text-base"
            disabled={!tracks.length}
            onClick={() => usePlayer.getState().playTracks(tracks, usePlayer.getState().shuffle ? undefined : 0)}
          >
            <Mark plain className="w-4" /> Abspielen
          </button>
          <button
            type="button"
            className="icon-btn"
            disabled={!tracks.length}
            onClick={playShuffled}
            aria-label="Zufällig abspielen"
            title="Zufällig abspielen"
          >
            <Shuffle size={20} />
          </button>
          <button
            type="button"
            className="icon-btn"
            disabled={!tracks.length}
            aria-label="Alle in die Warteschlange"
            title="Alle in die Warteschlange"
            onClick={() => {
              usePlayer.getState().enqueue(tracks);
              toast('Zur Warteschlange hinzugefügt');
            }}
          >
            <ListEnd size={20} />
          </button>
          {!isPlaylist && (
            <button
              type="button"
              className="icon-btn"
              disabled={!tracks.length}
              aria-label="Alle zur Playlist hinzufügen"
              title="Alle zur Playlist hinzufügen"
              onClick={() => openDialog({ kind: 'add', tracks })}
            >
              <ListPlus size={20} />
            </button>
          )}
          {actions}
        </div>
      </div>
    </header>
  );
}

export function HeaderSkeleton() {
  return (
    <div className="mb-6 flex flex-col gap-5 sm:flex-row sm:items-end lg:items-center">
      <div className="skeleton h-36 w-36 sm:h-48 sm:w-48 lg:h-32 lg:w-32" />
      <div className="flex-1 space-y-3">
        <div className="skeleton h-9 w-2/3" />
        <div className="skeleton h-4 w-1/3" />
        <div className="skeleton h-10 w-32" />
      </div>
    </div>
  );
}

export function AlbumGrid({ albums }: { albums: Album[] }) {
  return (
    <div className="card-grid">
      {albums.map((album) => (
        <Link key={album.id} to={`/album/${album.id}`} className="group min-w-0">
          <Cover url={album.cover_url} className="aspect-square w-full" />
          <span className="mt-2 block truncate font-medium group-hover:underline">{album.name}</span>
          <span className="block truncate text-sm text-mist">
            {[album.release_date.slice(0, 4), album.artist].filter(Boolean).join(' · ')}
          </span>
        </Link>
      ))}
    </div>
  );
}

export function ArtistGrid({ artists }: { artists: Artist[] }) {
  return (
    <div className="card-grid">
      {artists.map((artist) => (
        <Link key={artist.id} to={`/interpret/${artist.id}`} className="group min-w-0 text-center">
          <Cover url={artist.image_url} round className="aspect-square w-full" />
          <span className="mt-2 block truncate font-medium group-hover:underline">{artist.name}</span>
        </Link>
      ))}
    </div>
  );
}
