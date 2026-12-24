import { useDeferredValue, useEffect, useMemo, useState } from 'react';
import { Cover } from '../components/Cover';
import { SaveButton } from '../components/RadioPlayer';
import { Empty, Failure, RowSkeleton } from '../components/Status';
import { useStations, useCountries, useSavedStations } from '../lib/queries';
import type { Station } from '../lib/types';
import { useRadio } from '../player/radio';

const COUNTRY_KEY = 'dulidan.radio-country';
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

function StationRow({ station, active, onPlay }: { station: Station; active: boolean; onPlay: () => void }) {
  const about = [station.country && countryName(station.country), station.detail].filter(Boolean).join(' · ');
  return (
    <li className={`flex items-center rounded-lg pr-1 hover:bg-raised ${active ? 'bg-raised' : ''}`}>
      <button
        type="button"
        onClick={onPlay}
        aria-current={active || undefined}
        className="flex min-w-0 flex-1 items-center gap-3 p-2 text-left"
      >
        <Cover url={station.logo_url} className="h-12 w-12 !object-contain" />
        <span className="min-w-0 flex-1">
          <span className={`block truncate font-medium ${active ? 'text-accent' : ''}`}>{station.name}</span>
          <span className="block truncate text-sm text-mist">{about}</span>
        </span>
      </button>
      <SaveButton station={station} />
    </li>
  );
}

export function RadioPage() {
  const [text, setText] = useState('');
  const [country, setCountry] = useState(homeCountry);
  const query = useSettled(text.trim());
  const found = useStations(query, country);
  const countries = useCountries();
  const saved = useSavedStations();
  const active = useRadio((s) => s.station);

  const options = useMemo(
    () =>
      (countries.data ?? [])
        .map(({ code, count }) => ({ code, count, name: countryName(code) }))
        .sort((a, b) => a.name.localeCompare(b.name, 'de')),
    [countries.data],
  );
  const stations = useDeferredValue(found.data?.pages.flatMap((page) => page.stations));
  const kept = saved.data ?? [];
  const rows = (list: Station[]) => (
    <ul className="-mx-2">
      {list.map((station) => (
        <StationRow
          key={station.id}
          station={station}
          active={active?.id === station.id}
          onPlay={() => useRadio.getState().play(station)}
        />
      ))}
    </ul>
  );

  return (
    <>
      <h1 className="page-title mb-4">Radio</h1>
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
      {found.error && !stations ? (
        <Failure error={found.error} retry={found.refetch} />
      ) : !stations ? (
        <RowSkeleton />
      ) : stations.length === 0 ? (
        <Empty title="Kein Sender gefunden">
          {country ? 'Versuche es mit „Alle Länder“.' : 'Versuche einen anderen Namen.'}
        </Empty>
      ) : (
        rows(stations)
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
