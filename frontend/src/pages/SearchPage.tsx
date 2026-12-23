import { useQuery } from '@tanstack/react-query';
import { Search } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { AlbumGrid, ArtistGrid } from '../components/Collection';
import { Home } from '../components/Home';
import { CardSkeleton, Empty, Failure, RowSkeleton } from '../components/Status';
import { TrackList } from '../components/TrackRow';
import { api } from '../lib/api';
import type { SearchResult, SearchType, Track } from '../lib/types';
import { SEARCH_INPUT_ID } from '../player/useShortcuts';

const TABS: { type: SearchType; label: string }[] = [
  { type: 'track', label: 'Titel' },
  { type: 'album', label: 'Alben' },
  { type: 'artist', label: 'Interpreten' },
];
const TYPING_PAUSE = 400;

/** What people uploaded themselves, for everything the catalogue does not have. */
function Uploads({ query, automatic }: { query: string; automatic: boolean }) {
  const [asked, setAsked] = useState('');
  const enabled = automatic || asked === query;
  const { data, error, refetch } = useQuery({
    queryKey: ['uploads', query],
    queryFn: ({ signal }) => api.get<Track[]>(`/search/uploads?${new URLSearchParams({ q: query })}`, signal),
    enabled,
    staleTime: 10 * 60_000,
  });
  return (
    <section aria-label="Uploads" className="mt-6 border-t border-line pt-5">
      {!enabled ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-mist">Nicht dabei? Remixe, Live-Aufnahmen und Unveröffentlichtes gibt es oft nur dort.</p>
          <button type="button" className="btn" onClick={() => setAsked(query)}>
            Auf YouTube und SoundCloud suchen
          </button>
        </div>
      ) : (
        <>
          <h2 className="mb-2 text-xl font-semibold">Von YouTube und SoundCloud</h2>
          {error ? (
            <Failure error={error} retry={refetch} />
          ) : !data ? (
            <RowSkeleton />
          ) : data.length ? (
            <TrackList tracks={data} />
          ) : (
            <p className="text-mist">Auch dort gibt es nichts zu „{query}“.</p>
          )}
        </>
      )}
    </section>
  );
}

export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const query = params.get('q') ?? '';
  const type = TABS.find((tab) => tab.type === params.get('typ'))?.type ?? 'track';
  const [text, setText] = useState(query);

  useEffect(() => {
    const next = text.trim();
    if (next === query) return;
    const timer = setTimeout(() => setParams(next ? { q: next, typ: type } : {}, { replace: true }), TYPING_PAUSE);
    return () => clearTimeout(timer);
  }, [text, query, type, setParams]);

  const { data, error, isFetching, refetch } = useQuery({
    queryKey: ['search', type, query],
    queryFn: ({ signal }) =>
      api.get<SearchResult>(`/search?${new URLSearchParams({ q: query, type, limit: '20' })}`, signal),
    enabled: query.length > 1,
    // Keep the old hits on screen while typing, but not across tabs.
    placeholderData: (previous) => (previous?.type === type ? previous : undefined),
  });
  const searching = query.length > 1;
  const count = data ? data.tracks.length + data.albums.length + data.artists.length : 0;

  return (
    <>
      <h1 className="sr-only">Suche</h1>
      <div className="relative max-w-2xl">
        <Search size={20} className="absolute left-3 top-1/2 -translate-y-1/2 text-mist" aria-hidden />
        <input
          id={SEARCH_INPUT_ID}
          type="search"
          className="field !min-h-12 !pl-11"
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder="Titel, Album oder Interpret"
          aria-label="Musik suchen"
          autoComplete="off"
          maxLength={200}
        />
      </div>
      {searching && (
        <div role="tablist" aria-label="Ergebnisse" className="mb-3 mt-4 flex gap-1 border-b border-line">
          {TABS.map((tab) => (
            <button
              key={tab.type}
              type="button"
              role="tab"
              aria-selected={tab.type === type}
              onClick={() => setParams(query ? { q: query, typ: tab.type } : { typ: tab.type }, { replace: true })}
              className={`-mb-px min-h-11 border-b-2 px-4 text-sm font-semibold ${
                tab.type === type ? 'border-chalk text-chalk' : 'border-transparent text-mist hover:text-chalk'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      )}
      {query.length > 1 && type === 'track' && count === 0 && !isFetching && !error && data ? (
        <p>Im Katalog gibt es nichts zu „{query}“.</p>
      ) : query.length < 2 ? (
        <Home />
      ) : error ? (
        <Failure error={error} retry={refetch} />
      ) : !data ? (
        type === 'track' ? (
          <RowSkeleton />
        ) : (
          <CardSkeleton />
        )
      ) : count === 0 && !isFetching ? (
        <Empty title={`Keine Treffer für „${query}“`}>Prüfe die Schreibweise oder wechsle den Reiter.</Empty>
      ) : (
        <>
          <TrackList tracks={data.tracks} />
          <AlbumGrid albums={data.albums} />
          <ArtistGrid artists={data.artists} />
        </>
      )}
      {query.length > 1 && type === 'track' && !isFetching && (data || error) && (
        <Uploads key={query} query={query} automatic={count === 0} />
      )}
    </>
  );
}
