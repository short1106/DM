import { useQuery } from '@tanstack/react-query';
import { arrayMove } from '@dnd-kit/sortable';
import { Download, Pencil, Plus, Trash2 } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { CollectionHeader, HeaderSkeleton } from '../components/Collection';
import { Cover, PlaylistCover } from '../components/Cover';
import { Dialog } from '../components/Dialog';
import { openDialog } from '../components/dialogs';
import { LibraryImport } from '../components/LibraryImport';
import { SortableRows } from '../components/SortableRows';
import { CardSkeleton, Empty, Failure, RowSkeleton } from '../components/Status';
import { TrackRow } from '../components/TrackRow';
import { api } from '../lib/api';
import { countTracks, totalLength } from '../lib/format';
import {
  useDeletePlaylist,
  useImportPlaylist,
  usePlaylist,
  usePlaylists,
  useRemoveFromPlaylist,
  useReorderPlaylist,
  useUpdatePlaylist,
} from '../lib/queries';
import { toast } from '../lib/toast';
import type { PlaylistDetail, RemotePlaylist } from '../lib/types';
import { usePlayer } from '../player/store';

/** Links contain slashes, so they are reduced to `source:id` for the request path. */
function extractPlaylist(text: string): string | undefined {
  const link = text.match(/(deezer|spotify)(?:\.com\/(?:[\w-]+\/)*|:)playlist[/:](\w+)/i);
  if (link) return `${link[1].toLowerCase()}:${link[2]}`;
  return /^(\d{1,20}|[A-Za-z0-9]{22})$/.test(text) ? text : undefined;
}

function ImportDialog({ onClose }: { onClose: () => void }) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const importPlaylist = useImportPlaylist();
  const [text, setText] = useState('');
  const [invalid, setInvalid] = useState(false);
  const own = useQuery({
    queryKey: ['spotify-playlists'],
    queryFn: () => api.get<RemotePlaylist[]>('/spotify/playlists'),
    enabled: user?.spotify_connected ?? false,
  });

  const start = (id: string) =>
    importPlaylist.mutate(id, {
      onSuccess: (playlist) => {
        toast(`„${playlist.name}“ importiert`);
        navigate(`/playlist/${playlist.id}`);
      },
    });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const id = extractPlaylist(text.trim());
    setInvalid(!id);
    if (id) start(id);
  };

  return (
    <Dialog title="Musik mitbringen" onClose={onClose}>
      <section className="mb-5 border-b border-line pb-5">
        <h3 className="mb-2 font-semibold">Von Spotify</h3>
        <LibraryImport />
      </section>
      <h3 className="mb-2 font-semibold">Von Deezer</h3>
      <form onSubmit={submit}>
        <label className="block text-sm">
          Link oder ID einer Deezer-Playlist
          <input
            className="field mt-1"
            value={text}
            onChange={(event) => setText(event.target.value)}
            aria-invalid={invalid}
          />
        </label>
        {invalid && <p className="mt-2 text-sm text-alert">Das ist weder Link noch ID einer Playlist.</p>}
        {importPlaylist.error && <p className="mt-2 text-sm text-alert">{importPlaylist.error.message}</p>}
        <button type="submit" className="btn btn-primary mt-4" disabled={!text.trim() || importPlaylist.isPending}>
          {importPlaylist.isPending ? 'Wird importiert …' : 'Importieren'}
        </button>
      </form>
      {user?.spotify_available && !user.spotify_connected && (
        <p className="mt-5 border-t border-line pt-4 text-sm text-mist">
          Für Playlists von Spotify verbinde dein Konto in den{' '}
          <Link to="/einstellungen" className="text-chalk underline underline-offset-4">
            Einstellungen
          </Link>
          .
        </p>
      )}
      {user?.spotify_connected && (
        <section className="mt-5 border-t border-line pt-4">
          <h3 className="mb-2 text-sm font-semibold">Deine Spotify-Playlists</h3>
          {own.isPending && <RowSkeleton rows={4} />}
          {own.error && <Failure error={own.error} retry={own.refetch} />}
          <ul className="-mx-2">
            {own.data?.map((playlist) => (
              <li key={playlist.id}>
                <button
                  type="button"
                  disabled={importPlaylist.isPending}
                  onClick={() => start(playlist.id)}
                  className="flex w-full items-center gap-3 rounded-lg p-2 text-left hover:bg-raised disabled:opacity-50"
                >
                  <Cover url={playlist.cover_url} className="h-11 w-11" />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{playlist.name}</span>
                    <span className="block truncate text-xs text-mist">{playlist.owner}</span>
                  </span>
                  {playlist.total_tracks !== null && (
                    <span className="text-xs text-mist">{countTracks(playlist.total_tracks)}</span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </Dialog>
  );
}

export function PlaylistsPage() {
  const { data, error, refetch } = usePlaylists();
  const [importing, setImporting] = useState(false);
  return (
    <>
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <h1 className="page-title">Playlists</h1>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn btn-primary" onClick={() => openDialog({ kind: 'create' })}>
            <Plus size={18} aria-hidden /> Anlegen
          </button>
          <button type="button" className="btn" onClick={() => setImporting(true)}>
            <Download size={18} aria-hidden /> Importieren
          </button>
        </div>
      </div>
      {error ? (
        <Failure error={error} retry={refetch} />
      ) : !data ? (
        <CardSkeleton />
      ) : data.length === 0 ? (
        <Empty title="Noch keine Playlist">Lege eine an oder bring deine Musik von Spotify oder Deezer mit.</Empty>
      ) : (
        <div className="card-grid">
          {data.map((playlist) => (
            <Link key={playlist.id} to={`/playlist/${playlist.id}`} className="group min-w-0">
              <PlaylistCover url={playlist.cover_url} />
              <span className="mt-2 block truncate font-medium group-hover:underline">{playlist.name}</span>
              <span className="text-sm text-mist">{countTracks(playlist.track_count)}</span>
            </Link>
          ))}
        </div>
      )}
      {importing && <ImportDialog onClose={() => setImporting(false)} />}
    </>
  );
}

function EditDialog({ playlist, onClose }: { playlist: PlaylistDetail; onClose: () => void }) {
  const update = useUpdatePlaylist(playlist.id);
  const [name, setName] = useState(playlist.name);
  const [description, setDescription] = useState(playlist.description);
  return (
    <Dialog title="Playlist bearbeiten" onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          update.mutate({ name: name.trim(), description: description.trim() });
          onClose();
        }}
      >
        <label className="block text-sm">
          Name
          <input
            className="field mt-1"
            value={name}
            maxLength={200}
            onChange={(event) => setName(event.target.value)}
          />
        </label>
        <label className="block text-sm">
          Beschreibung
          <textarea
            className="field mt-1 py-2"
            rows={3}
            value={description}
            maxLength={1000}
            onChange={(event) => setDescription(event.target.value)}
          />
        </label>
        <button type="submit" className="btn btn-primary" disabled={!name.trim()}>
          Speichern
        </button>
      </form>
    </Dialog>
  );
}

function DeleteDialog({ playlist, onClose }: { playlist: PlaylistDetail; onClose: () => void }) {
  const navigate = useNavigate();
  const remove = useDeletePlaylist();
  return (
    <Dialog title="Playlist löschen" onClose={onClose}>
      <p>„{playlist.name}“ wird endgültig gelöscht. Die Titel bleiben über die Suche verfügbar.</p>
      <div className="mt-5 flex gap-2">
        <button
          type="button"
          className="btn border-alert text-alert"
          onClick={() => {
            remove.mutate(playlist.id);
            navigate('/playlists');
          }}
        >
          Playlist löschen
        </button>
        <button type="button" className="btn" onClick={onClose}>
          Abbrechen
        </button>
      </div>
    </Dialog>
  );
}

export function PlaylistPage() {
  const id = Number(useParams().id);
  const { data, error, refetch } = usePlaylist(id);
  const reorder = useReorderPlaylist(id);
  const remove = useRemoveFromPlaylist(id);
  const playTracks = usePlayer((s) => s.playTracks);
  const [dialog, setDialog] = useState<'edit' | 'delete' | null>(null);

  if (error) return <Failure error={error} retry={refetch} />;
  if (!data) {
    return (
      <>
        <HeaderSkeleton />
        <RowSkeleton />
      </>
    );
  }
  const tracks = data.items.map((item) => item.track);
  return (
    <>
      <CollectionHeader
        title={data.name}
        cover={data.cover_url}
        tracks={tracks}
        isPlaylist
        actions={
          <>
            <button type="button" className="icon-btn" onClick={() => setDialog('edit')} aria-label="Playlist bearbeiten">
              <Pencil size={18} />
            </button>
            <button type="button" className="icon-btn" onClick={() => setDialog('delete')} aria-label="Playlist löschen">
              <Trash2 size={18} />
            </button>
          </>
        }
      >
        {data.description && <p className="break-words">{data.description}</p>}
        <span className="text-sm">
          {countTracks(tracks.length)}
          {tracks.length > 0 && ` · ${totalLength(tracks)}`}
        </span>
      </CollectionHeader>
      {tracks.length === 0 && (
        <Empty title="Diese Playlist ist leer">
          <Link to="/suche" className="text-chalk underline underline-offset-4">
            Suche Musik
          </Link>{' '}
          und füge sie über das Menü am Titel hinzu.
        </Empty>
      )}
      <SortableRows
        items={data.items}
        idOf={(item) => String(item.id)}
        onMove={(from, to) => reorder.mutate(arrayMove(data.items, from, to))}
      >
        {(item, index, handle) => (
          <TrackRow
            track={item.track}
            handle={handle}
            onPlay={() => playTracks(tracks, index)}
            onRemove={() => remove.mutate(item)}
            removeLabel="Aus Playlist entfernen"
          />
        )}
      </SortableRows>
      {dialog === 'edit' && <EditDialog playlist={data} onClose={() => setDialog(null)} />}
      {dialog === 'delete' && <DeleteDialog playlist={data} onClose={() => setDialog(null)} />}
    </>
  );
}
