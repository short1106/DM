import { useMutation, useQuery } from '@tanstack/react-query';
import { ListMusic, Plus } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { create } from 'zustand';
import { api } from '../lib/api';
import { formatTime, countTracks } from '../lib/format';
import { keys, queryClient, useAddToPlaylist, useCreatePlaylist, usePlaylists } from '../lib/queries';
import { toast } from '../lib/toast';
import type { Candidate, Track } from '../lib/types';
import { usePlayer } from '../player/store';
import { Dialog } from './Dialog';
import { Cover } from './Cover';
import { Failure, RowSkeleton } from './Status';

type Open = { kind: 'candidates'; track: Track } | { kind: 'add'; tracks: Track[] } | { kind: 'create' } | null;

export const useDialog = create<{ open: Open }>(() => ({ open: null }));
export const openDialog = (open: Open) => useDialog.setState({ open });
const close = () => openDialog(null);

export function Dialogs() {
  const open = useDialog((s) => s.open);
  if (open?.kind === 'candidates') return <CandidateDialog track={open.track} />;
  if (open?.kind === 'add') return <AddDialog tracks={open.tracks} />;
  if (open?.kind === 'create') return <CreateDialog />;
  return null;
}

function CandidateDialog({ track }: { track: Track }) {
  const { data, error, isPending, refetch } = useQuery({
    queryKey: keys.candidates(track.id),
    queryFn: ({ signal }) => api.get<Candidate[]>(`/resolve/${track.id}/candidates`, signal),
  });
  const choose = useMutation({
    mutationFn: (youtubeId: string) => api.put<Track>(`/resolve/${track.id}`, { youtube_id: youtubeId }),
    onSuccess: (updated) => {
      queryClient.setQueryData<Candidate[]>(keys.candidates(track.id), (old) =>
        old?.map((c) => ({ ...c, selected: c.youtube_id === updated.youtube_id })),
      );
      usePlayer.getState().replaceTrack(updated);
      toast('Version übernommen');
      close();
    },
  });

  return (
    <Dialog title="Andere Version wählen" onClose={close}>
      <p className="mb-4 text-sm text-mist">
        {track.title} · {track.artist} · {formatTime(track.duration_ms / 1000)}
      </p>
      {isPending && <RowSkeleton rows={5} />}
      {error && <Failure error={error} retry={refetch} />}
      {data?.length === 0 && <p>YouTube hat dazu keine Ergebnisse.</p>}
      <ul className="-mx-2">
        {data?.map((candidate) => (
          <li key={candidate.youtube_id}>
            <button
              type="button"
              disabled={choose.isPending}
              onClick={() => choose.mutate(candidate.youtube_id)}
              className="flex w-full items-center gap-3 rounded-lg p-2 text-left hover:bg-raised disabled:opacity-50"
            >
              <Cover url={candidate.thumbnail_url} className="h-12 w-20" />
              <span className="min-w-0 flex-1">
                <span className="line-clamp-2 text-sm font-semibold">{candidate.title}</span>
                <span className="block truncate text-xs text-mist">{candidate.channel}</span>
                <span className="block text-xs text-mist">
                  {candidate.duration_ms ? formatTime(candidate.duration_ms / 1000) : 'Länge unbekannt'}
                  {candidate.score === null
                    ? ' · Länge passt nicht'
                    : ` · Übereinstimmung ${Math.max(0, Math.round(candidate.score))} von 100`}
                </span>
              </span>
              {candidate.selected && <span className="text-xs font-semibold text-accent">Aktuell</span>}
            </button>
          </li>
        ))}
      </ul>
    </Dialog>
  );
}

function AddDialog({ tracks }: { tracks: Track[] }) {
  const { data, error, isPending, refetch } = usePlaylists();
  const add = useAddToPlaylist();
  const createPlaylist = useCreatePlaylist();
  const [name, setName] = useState('');

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) return;
    const playlist = await createPlaylist.mutateAsync(name).catch(() => null);
    if (!playlist) return;
    close();
    add.mutate({ playlist, tracks });
  };

  return (
    <Dialog title="Zur Playlist hinzufügen" onClose={close}>
      <form onSubmit={submit} className="mb-4 flex gap-2">
        <input
          className="field"
          value={name}
          maxLength={200}
          onChange={(event) => setName(event.target.value)}
          placeholder="Neue Playlist"
          aria-label="Name der neuen Playlist"
        />
        <button type="submit" className="btn" disabled={!name.trim() || createPlaylist.isPending}>
          <Plus size={18} aria-hidden /> Anlegen
        </button>
      </form>
      {isPending && <RowSkeleton rows={3} />}
      {error && <Failure error={error} retry={refetch} />}
      <ul className="-mx-2">
        {data?.map((playlist) => (
          <li key={playlist.id}>
            <button
              type="button"
              onClick={() => {
                close();
                add.mutate({ playlist, tracks });
              }}
              className="flex w-full items-center gap-3 rounded-lg p-2 text-left hover:bg-raised"
            >
              <Cover url={playlist.cover_url} className="h-11 w-11" />
              <span className="min-w-0 flex-1 truncate">{playlist.name}</span>
              <span className="text-xs text-mist">{countTracks(playlist.track_count)}</span>
            </button>
          </li>
        ))}
      </ul>
    </Dialog>
  );
}

function CreateDialog() {
  const createPlaylist = useCreatePlaylist();
  const [name, setName] = useState('');
  return (
    <Dialog title="Playlist anlegen" onClose={close}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          createPlaylist.mutate(name, { onSuccess: close });
        }}
      >
        <label className="block text-sm">
          Name
          <input
            className="field mt-1"
            value={name}
            maxLength={200}
            autoFocus
            onChange={(event) => setName(event.target.value)}
          />
        </label>
        <button type="submit" className="btn btn-primary mt-4" disabled={!name.trim() || createPlaylist.isPending}>
          <ListMusic size={18} aria-hidden /> Playlist anlegen
        </button>
      </form>
    </Dialog>
  );
}
