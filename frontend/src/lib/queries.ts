import { QueryClient, useInfiniteQuery, useMutation, useQuery, type QueryKey } from '@tanstack/react-query';
import { api, ApiError, errorMessage } from './api';
import { toast } from './toast';
import type { Favorites, LibraryImport, ListItem, Lyrics, Me, Playlist, PlaylistDetail, Settings, Source, Station, StationPage, Track } from './types';

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5 * 60_000,
      gcTime: 30 * 60_000,
      refetchOnWindowFocus: false,
      // The server already retries upstream failures, only a lost connection is worth another go.
      retry: (count, error) => count < 2 && error instanceof ApiError && error.status === 0,
    },
    mutations: { onError: (error) => toast(errorMessage(error), 'error') },
  },
});

export const keys = {
  me: ['me'] as const,
  settings: ['settings'] as const,
  playlists: ['playlists'] as const,
  playlist: (id: number) => ['playlist', id] as const,
  favorites: ['favorites'] as const,
  sources: ['sources'] as const,
  history: ['history'] as const,
  libraryImport: ['library-import'] as const,
  savedStations: ['radio', 'saved'] as const,
  candidates: (id: number) => ['candidates', id] as const,
};

/** Asked again whenever a page shows it, playing a title changes it. */
export const useHistory = () =>
  useQuery({
    queryKey: keys.history,
    queryFn: () => api.get<Track[]>('/history'),
    refetchOnMount: 'always',
  });

export const useMe = (enabled = true) =>
  useQuery({ queryKey: keys.me, queryFn: () => api.get<Me>('/me'), enabled });

export const useSettings = (enabled = true) =>
  useQuery({ queryKey: keys.settings, queryFn: () => api.get<Settings>('/settings'), enabled });

export const usePlaylists = () =>
  useQuery({ queryKey: keys.playlists, queryFn: () => api.get<Playlist[]>('/playlists') });

export const usePlaylist = (id: number) =>
  useQuery({
    queryKey: keys.playlist(id),
    queryFn: () => api.get<PlaylistDetail>(`/playlists/${id}`),
  });

export const useFavorites = () =>
  useQuery({ queryKey: keys.favorites, queryFn: () => api.get<Favorites>('/favorites') });

const useSources = (): Source[] =>
  useQuery({
    queryKey: keys.sources,
    queryFn: () => api.get<Source[]>('/sources'),
    refetchInterval: 60_000,
    staleTime: 0,
  }).data ?? [];

/** Sources that are down for everyone right now and come back by themselves. */
export const useDegradedSources = () =>
  useSources().filter((source) => source.status === 'degraded' && !source.problem);

/** Set when YouTube asks for a sign-in, which only new cookies can solve. */
export const useCookieProblem = () => useSources().find((source) => source.problem)?.problem ?? null;

/** Apply an optimistic change to a cached query and return a function that undoes it. */
async function optimistic<T>(key: QueryKey, change: (old: T) => T): Promise<() => void> {
  await queryClient.cancelQueries({ queryKey: key });
  const previous = queryClient.getQueryData<T>(key);
  if (previous !== undefined) queryClient.setQueryData<T>(key, change(previous));
  return () => queryClient.setQueryData(key, previous);
}

function rollback(error: unknown, undo: (() => void) | undefined): void {
  undo?.();
  toast(errorMessage(error), 'error');
}

const refreshPlaylists = () => queryClient.invalidateQueries({ queryKey: keys.playlists });

function storePlaylist(playlist: PlaylistDetail): void {
  queryClient.setQueryData(keys.playlist(playlist.id), playlist);
  void refreshPlaylists();
}

export const useCreatePlaylist = () =>
  useMutation({
    mutationFn: (name: string) => api.post<PlaylistDetail>('/playlists', { name }),
    onSuccess: storePlaylist,
  });

export const useImportPlaylist = () =>
  useMutation({
    mutationFn: (reference: string) =>
      api.post<PlaylistDetail>(`/playlists/${encodeURIComponent(reference)}/import`),
    onSuccess: storePlaylist,
  });

/** Null if there are none for this title. */
export const useLyrics = (trackId: number) =>
  useQuery({
    queryKey: ['lyrics', trackId],
    queryFn: ({ signal }) => api.get<Lyrics | null>(`/tracks/${trackId}/lyrics`, signal),
    staleTime: Infinity,
  });

// --- Radio ---

export const useStations = (query: string, country: string) =>
  useInfiniteQuery({
    queryKey: ['radio', query, country],
    queryFn: ({ pageParam, signal }) => {
      const params = new URLSearchParams({
        q: query,
        country,
        offset: String(pageParam),
        // The browser refuses plain http inside a page that was opened with https.
        secure: String(window.location.protocol === 'https:'),
      });
      return api.get<StationPage>(`/radio/stations?${params}`, signal);
    },
    initialPageParam: 0,
    getNextPageParam: (page) => page.next_offset,
  });

export const useCountries = () =>
  useQuery({
    queryKey: ['radio', 'countries'],
    queryFn: ({ signal }) => api.get<{ code: string; count: number }[]>('/radio/countries', signal),
    staleTime: Infinity,
  });

export const useSavedStations = () =>
  useQuery({
    queryKey: keys.savedStations,
    queryFn: ({ signal }) => api.get<Station[]>('/radio/saved', signal),
  });

export const useSaveStation = () =>
  useMutation({
    mutationFn: async ({ station, saved }: { station: Station; saved: boolean }) => {
      const path = `/radio/saved/${encodeURIComponent(station.id)}`;
      await (saved ? api.put(path) : api.delete(path));
    },
    onMutate: ({ station, saved }) =>
      optimistic<Station[]>(keys.savedStations, (old) => {
        const others = old.filter((entry) => entry.id !== station.id);
        return saved ? [...others, station].sort((a, b) => a.name.localeCompare(b.name)) : others;
      }),
    onError: (error, _change, undo) => rollback(error, undo),
  });

// --- Import from a file ---

/** Follows a running import. Lists show up in the library as they are completed. */
export const useImport = () =>
  useQuery({
    queryKey: keys.libraryImport,
    queryFn: async ({ signal }) => {
      const before = queryClient.getQueryData<LibraryImport | null>(keys.libraryImport);
      const job = (await api.get<LibraryImport | undefined>('/imports', signal)) ?? null;
      if (job?.favorites !== before?.favorites || job?.playlists !== before?.playlists) {
        void refreshPlaylists();
        void queryClient.invalidateQueries({ queryKey: keys.favorites });
        void queryClient.invalidateQueries({ queryKey: ['playlist'] });
      }
      return job;
    },
    staleTime: 0,
    refetchInterval: (query) => (query.state.data?.state === 'running' ? 1500 : false),
  });

const storeImport = (job: LibraryImport) => queryClient.setQueryData(keys.libraryImport, job);

export const useUploadLibrary = () =>
  useMutation({
    mutationFn: (file: File) => api.post<LibraryImport>(`/imports?name=${encodeURIComponent(file.name.slice(-300))}`, file),
    onSuccess: storeImport,
    // The dialog shows the reason next to the button.
    onError: () => undefined,
  });

export const useStartImport = () =>
  useMutation({
    mutationFn: (lists: number[]) => api.post<LibraryImport>('/imports/start', { lists }),
    onSuccess: storeImport,
  });

export const useDiscardImport = () =>
  useMutation({
    mutationFn: () => api.delete('/imports'),
    onSuccess: () => queryClient.setQueryData(keys.libraryImport, null),
  });

export const useUpdatePlaylist = (id: number) =>
  useMutation({
    mutationFn: (body: { name: string; description: string }) => api.patch<PlaylistDetail>(`/playlists/${id}`, body),
    onMutate: (body) => optimistic<PlaylistDetail>(keys.playlist(id), (old) => ({ ...old, ...body })),
    onError: (error, _body, undo) => rollback(error, undo),
    onSuccess: storePlaylist,
  });

export const useDeletePlaylist = () =>
  useMutation({
    mutationFn: (id: number) => api.delete(`/playlists/${id}`),
    onMutate: (id) => optimistic<Playlist[]>(keys.playlists, (old) => old.filter((p) => p.id !== id)),
    onError: (error, _id, undo) => rollback(error, undo),
    onSuccess: (_result, id) => {
      queryClient.removeQueries({ queryKey: keys.playlist(id) });
      void queryClient.invalidateQueries({ queryKey: keys.favorites });
      void refreshPlaylists();
    },
  });

export const useAddToPlaylist = () =>
  useMutation({
    mutationFn: ({ playlist, tracks }: { playlist: Playlist; tracks: Track[] }) =>
      api.post<PlaylistDetail>(`/playlists/${playlist.id}/items`, { track_ids: tracks.map((t) => t.id) }),
    onMutate: ({ playlist, tracks }) =>
      optimistic<Playlist[]>(keys.playlists, (old) =>
        old.map((p) => (p.id === playlist.id ? { ...p, track_count: p.track_count + tracks.length } : p)),
      ),
    onError: (error, _input, undo) => rollback(error, undo),
    onSuccess: (detail) => {
      storePlaylist(detail);
      void queryClient.invalidateQueries({ queryKey: keys.favorites });
      toast(`Zu „${detail.name}“ hinzugefügt`);
    },
  });

export const useRemoveFromPlaylist = (id: number) =>
  useMutation({
    mutationFn: (item: ListItem) => api.delete(`/playlists/${id}/items/${item.id}`),
    onMutate: (item) =>
      optimistic<PlaylistDetail>(keys.playlist(id), (old) => ({
        ...old,
        track_count: old.track_count - 1,
        items: old.items.filter((i) => i.id !== item.id),
      })),
    onError: (error, _item, undo) => rollback(error, undo),
    onSuccess: () => {
      void refreshPlaylists();
      void queryClient.invalidateQueries({ queryKey: keys.favorites });
    },
  });

export const useReorderPlaylist = (id: number) =>
  useMutation({
    scope: { id: `reorder-${id}` },
    mutationFn: (items: ListItem[]) =>
      api.put<PlaylistDetail>(`/playlists/${id}/reorder`, { item_ids: items.map((i) => i.id) }),
    onMutate: (items) => optimistic<PlaylistDetail>(keys.playlist(id), (old) => ({ ...old, items })),
    onError: (error, _items, undo) => {
      rollback(error, undo);
      void queryClient.invalidateQueries({ queryKey: keys.playlist(id) });
    },
    onSuccess: () => void refreshPlaylists(),
  });

async function setFavorite(track: Track, favorite: boolean): Promise<void> {
  const undo = await optimistic<Favorites>(keys.favorites, (old) => ({
    ...old,
    track_ids: favorite ? [...old.track_ids, track.id] : old.track_ids.filter((id) => id !== track.id),
  }));
  try {
    const path = `/favorites/${track.id}`;
    const result = await (favorite ? api.put<Favorites>(path) : api.delete<Favorites>(path));
    queryClient.setQueryData(keys.favorites, result);
    if (result.playlist_id !== null) {
      void queryClient.invalidateQueries({ queryKey: keys.playlist(result.playlist_id) });
    }
    void refreshPlaylists();
  } catch (error) {
    rollback(error, undo);
  }
}

export function toggleFavorite(track: Track): void {
  const favorites = queryClient.getQueryData<Favorites>(keys.favorites);
  if (favorites) void setFavorite(track, !favorites.track_ids.includes(track.id));
}
