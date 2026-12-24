import { X } from 'lucide-react';
import { useDeferredValue, useEffect, useMemo, useRef, useState } from 'react';
import { Navigate, NavLink, useParams } from 'react-router-dom';
import { Cover } from '../components/Cover';
import { SaveButton } from '../components/RadioPlayer';
import { Empty, Failure, RowSkeleton } from '../components/Status';
import { useChannels, useCountries, useSavedChannels } from '../lib/queries';
import type { Channel, ChannelKind } from '../lib/types';
import { useLive } from '../player/live';
import { openStreams } from '../player/stream';

const COUNTRY_KEY = 'dulidan.live-country';
const countryNames = new Intl.DisplayNames('de', { type: 'region', fallback: 'code' });

function countryName(code: string): string {
  try {
    return countryNames.of(code) ?? code;
  } catch {
    return code;
  }
}

const homeCountry = () => localStorage.getItem(COUNTRY_KEY) ?? navigator.language.split('-')[1]?.toUpperCase() ?? 'DE';

function useSettled(value: string, delay = 300): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return settled;
}

/** Leaving the page ends the programme, picture-in-picture included. */
function Television({ channel, onClose }: { channel: Channel; onClose: () => void }) {
  const ref = useRef<HTMLVideoElement>(null);
  const [state, setState] = useState<'loading' | 'playing' | 'failed'>('loading');

  useEffect(() => {
    const video = ref.current;
    if (!video) return;
    setState('loading');
    video.scrollIntoView({ block: 'center' });
    return openStreams(video, channel.streams, channel.hls, {
      onFailed: () => setState('failed'),
      // The controls of the video start it.
      onBlocked: () => setState('playing'),
    });
  }, [channel]);

  return (
    <section aria-label="Fernseher" className="mb-6 max-w-4xl">
      <div className="mb-2 flex items-center gap-2">
        <h2 className="min-w-0 flex-1 truncate text-xl font-semibold">{channel.name}</h2>
        <SaveButton channel={channel} />
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Fernseher schließen">
          <X size={20} />
        </button>
      </div>
      <video
        ref={ref}
        controls
        playsInline
        className="aspect-video w-full rounded-xl bg-black"
        onPlaying={() => setState('playing')}
      />
      <p role="status" className={`mt-2 min-h-5 text-sm ${state === 'failed' ? 'text-alert' : 'text-mist'}`}>
        {state === 'loading' && 'Verbindung wird aufgebaut …'}
        {state === 'failed' &&
          'Dieser Sender läuft gerade nicht. Entweder sendet er nicht, oder er erlaubt das Abspielen hier nicht.'}
      </p>
    </section>
  );
}

function ChannelRow({ channel, active, onPlay }: { channel: Channel; active: boolean; onPlay: () => void }) {
  const about = [channel.country && countryName(channel.country), channel.detail].filter(Boolean).join(' · ');
  return (
    <li className={`flex items-center rounded-lg pr-1 hover:bg-raised ${active ? 'bg-raised' : ''}`}>
      <button
        type="button"
        onClick={onPlay}
        aria-current={active || undefined}
        className="flex min-w-0 flex-1 items-center gap-3 p-2 text-left"
      >
        <Cover url={channel.logo_url} className="h-12 w-12 !object-contain" />
        <span className="min-w-0 flex-1">
          <span className={`block truncate font-medium ${active ? 'text-accent' : ''}`}>{channel.name}</span>
          <span className="block truncate text-sm text-mist">{about}</span>
        </span>
      </button>
      <SaveButton channel={channel} />
    </li>
  );
}

export function LivePage() {
  const { kind } = useParams();
  if (kind !== 'radio' && kind !== 'tv') return <Navigate to="/live/radio" replace />;
  return <Channels key={kind} kind={kind} />;
}

function Channels({ kind }: { kind: ChannelKind }) {
  const [text, setText] = useState('');
  const [country, setCountry] = useState(homeCountry);
  const [watched, setWatched] = useState<Channel | null>(null);
  const query = useSettled(text.trim());
  const found = useChannels(kind, query, country);
  const countries = useCountries(kind);
  const saved = useSavedChannels();
  const station = useLive((s) => s.channel);
  const musicStarted = useLive((s) => !s.watching);

  const options = useMemo(
    () =>
      (countries.data ?? [])
        .map(({ code, count }) => ({ code, count, name: countryName(code) }))
        .sort((a, b) => a.name.localeCompare(b.name, 'de')),
    [countries.data],
  );
  const channels = useDeferredValue(found.data?.pages.flatMap((page) => page.channels));
  const kept = saved.data?.filter((channel) => channel.kind === kind) ?? [];
  const active = kind === 'radio' ? station : watched;

  const play = (channel: Channel) => {
    if (kind === 'radio') useLive.getState().play(channel);
    else if (useLive.getState().watch(true)) setWatched(channel);
  };

  // Ends TV when the page is left and when music starts.
  useEffect(() => () => void useLive.getState().watch(false), []);
  useEffect(() => {
    if (musicStarted) setWatched(null);
  }, [musicStarted]);

  const tab = ({ isActive }: { isActive: boolean }) => `btn ${isActive ? 'btn-primary' : ''}`;
  const rows = (list: Channel[]) => (
    <ul className="-mx-2">
      {list.map((channel) => (
        <ChannelRow
          key={channel.id}
          channel={channel}
          active={active?.kind === channel.kind && active.id === channel.id}
          onPlay={() => play(channel)}
        />
      ))}
    </ul>
  );

  return (
    <>
      <h1 className="page-title mb-4">Radio & TV</h1>
      <nav aria-label="Art der Sender" className="mb-5 flex gap-2">
        <NavLink to="/live/radio" className={tab}>
          Radio
        </NavLink>
        <NavLink to="/live/tv" className={tab}>
          Fernsehen
        </NavLink>
      </nav>
      {watched && <Television channel={watched} onClose={() => useLive.getState().watch(false)} />}
      {kept.length > 0 && !query && (
        <section className="mb-6">
          <h2 className="mb-2 text-xl font-semibold">Deine Sender</h2>
          {rows(kept)}
        </section>
      )}
      <div className="mb-4 flex max-w-2xl flex-wrap gap-2">
        <input
          type="search"
          className="field min-w-0 flex-1 basis-56"
          value={text}
          maxLength={100}
          onChange={(event) => setText(event.target.value)}
          placeholder="Sender suchen"
          aria-label="Sender suchen"
        />
        <select
          className="field min-w-0 flex-1 basis-44"
          value={country}
          onChange={(event) => {
            setCountry(event.target.value);
            localStorage.setItem(COUNTRY_KEY, event.target.value);
          }}
          aria-label="Land"
        >
          <option value="">Alle Länder</option>
          {country && !options.some(({ code }) => code === country) && (
            <option value={country}>{countryName(country)}</option>
          )}
          {options.map(({ code, count, name }) => (
            <option key={code} value={code}>
              {name} ({count})
            </option>
          ))}
        </select>
      </div>
      {found.error && !channels ? (
        <Failure error={found.error} retry={found.refetch} />
      ) : !channels ? (
        <RowSkeleton />
      ) : channels.length === 0 ? (
        <Empty title="Kein Sender gefunden">
          {country ? 'Versuche es mit „Alle Länder“.' : 'Versuche einen anderen Namen.'}
        </Empty>
      ) : (
        rows(channels)
      )}
      {found.hasNextPage && (
        <button
          type="button"
          className="btn mt-4"
          disabled={found.isFetchingNextPage}
          onClick={() => void found.fetchNextPage()}
        >
          {found.isFetchingNextPage ? 'Wird geladen …' : 'Mehr Sender'}
        </button>
      )}
    </>
  );
}
