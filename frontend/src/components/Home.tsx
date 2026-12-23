import { Link } from 'react-router-dom';
import { countTracks } from '../lib/format';
import { useHistory, usePlaylists } from '../lib/queries';
import { usePlayer } from '../player/store';
import { Cover, PlaylistCover } from './Cover';
import { CardSkeleton, Failure } from './Status';

const RECENT = 6;
const PLAYLISTS = 10;

/** What to go on with, shown until something is searched for. */
export function Home() {
  const history = useHistory();
  const playlists = usePlaylists();
  const playing = usePlayer((s) => s.queue[s.index]?.track.id);

  if (history.error && playlists.error) return <Failure error={history.error} retry={history.refetch} />;
  if (history.isPending || playlists.isPending) {
    return (
      <div className="mt-8">
        <CardSkeleton />
      </div>
    );
  }
  const recent = history.data ?? [];
  // Playlists that can be played first, the empty ones are only a reminder.
  const lists = [...(playlists.data ?? [])].sort((a, b) => Number(b.track_count > 0) - Number(a.track_count > 0));

  return (
    <div className="mt-8 space-y-10">
      {recent.length ? (
        <section aria-labelledby="recent">
          <h2 id="recent" className="mb-4 text-2xl font-extrabold tracking-tight">
            Zuletzt gehört
          </h2>
          <div className="grid gap-2 sm:grid-cols-2 2xl:grid-cols-3">
            {recent.slice(0, RECENT).map((track, index) => (
              <button
                key={track.id}
                type="button"
                onClick={() => usePlayer.getState().playTracks(recent, index)}
                aria-current={track.id === playing || undefined}
                className={`flex min-w-0 items-center gap-3 overflow-hidden rounded-lg pr-3 text-left transition-colors hover:bg-raised ${
                  track.id === playing ? 'bg-raised' : 'bg-panel'
                }`}
              >
                <Cover url={track.cover_url} className="h-16 w-16 !rounded-none" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-semibold">{track.title}</span>
                  <span className="block truncate text-sm text-mist">{track.artist}</span>
                </span>
              </button>
            ))}
          </div>
        </section>
      ) : (
        <section>
          <h2 className="text-3xl font-extrabold tracking-tight">Was möchtest du hören?</h2>
          <p className="mt-2 max-w-md text-mist">
            Such oben nach einem Song. Was du hörst, findest du danach hier wieder.
          </p>
          <div className="mt-5 flex flex-wrap gap-2">
            <Link to="/playlists" className="btn">
              Playlist importieren
            </Link>
            <Link to="/jam" className="btn">
              Zusammen hören
            </Link>
          </div>
        </section>
      )}
      {lists.length > 0 && (
        <section aria-labelledby="lists">
          <div className="mb-4 flex items-baseline justify-between gap-3">
            <h2 id="lists" className="text-2xl font-extrabold tracking-tight">
              Deine Playlists
            </h2>
            {lists.length > PLAYLISTS && (
              <Link to="/playlists" className="text-sm text-mist hover:text-chalk">
                Alle anzeigen
              </Link>
            )}
          </div>
          <div className="card-grid">
            {lists.slice(0, PLAYLISTS).map((playlist) => (
              <Link key={playlist.id} to={`/playlist/${playlist.id}`} className="group min-w-0">
                <PlaylistCover url={playlist.cover_url} />
                <span className="mt-2 block truncate font-medium group-hover:underline">{playlist.name}</span>
                <span className="text-sm text-mist">{countTracks(playlist.track_count)}</span>
              </Link>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
