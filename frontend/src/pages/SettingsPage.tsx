import { useMutation } from '@tanstack/react-query';
import { useEffect, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { Failure } from '../components/Status';
import { api } from '../lib/api';
import { keys, queryClient, useSettings } from '../lib/queries';
import { toast } from '../lib/toast';
import type { Settings } from '../lib/types';

function SpotifyAccount() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();

  useEffect(() => {
    const failure = params.get('spotify_error');
    if (!failure && !params.has('spotify')) return;
    toast(failure ?? 'Spotify-Konto verbunden', failure ? 'error' : 'info');
    setParams({}, { replace: true });
  }, [params, setParams]);

  const connect = useMutation({
    mutationFn: () => api.get<{ authorize_url: string }>('/auth/spotify/login'),
    onSuccess: ({ authorize_url }) => window.location.assign(authorize_url),
  });
  const disconnect = useMutation({
    mutationFn: () => api.delete('/auth/spotify'),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.me }),
  });

  return (
    <section className="mb-10">
      <h2 className="text-xl font-semibold">Spotify-Konto</h2>
      <p className="mb-4 mt-1 text-mist">
        Nur für den Import deiner eigenen Playlists nötig. Suchen und Hören funktionieren ohne.
      </p>
      {user?.spotify_connected ? (
        <button type="button" className="btn" disabled={disconnect.isPending} onClick={() => disconnect.mutate()}>
          Verbindung trennen
        </button>
      ) : (
        <button type="button" className="btn" disabled={connect.isPending} onClick={() => connect.mutate()}>
          Mit Spotify verbinden
        </button>
      )}
    </section>
  );
}

const CHAINS = [
  { value: 'youtube,soundcloud', label: 'YouTube, dann SoundCloud' },
  { value: 'soundcloud,youtube', label: 'SoundCloud, dann YouTube' },
  { value: 'youtube', label: 'Nur YouTube' },
  { value: 'soundcloud', label: 'Nur SoundCloud' },
];

function PlaybackForm({ initial, isAdmin }: { initial: Settings; isAdmin: boolean }) {
  const [form, setForm] = useState(initial);
  const save = useMutation({
    mutationFn: () => {
      const { cookies_path, proxy, ...personal } = form;
      return api.put<Settings>('/settings', isAdmin ? { ...personal, cookies_path, proxy } : personal);
    },
    onSuccess: (settings) => {
      queryClient.setQueryData(keys.settings, settings);
      setForm(settings);
      toast('Einstellungen gespeichert');
    },
  });
  const change = (patch: Partial<Settings>) => setForm((old) => ({ ...old, ...patch }));

  return (
    <form
      className="space-y-5"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        save.mutate();
      }}
    >
      <label className="block">
        Audioquellen
        <select
          className="field mt-1"
          value={form.audio_chain}
          onChange={(event) => change({ audio_chain: event.target.value })}
        >
          {CHAINS.map((chain) => (
            <option key={chain.value} value={chain.value}>
              {chain.label}
            </option>
          ))}
        </select>
        <span className="mt-1 block text-sm text-mist">
          Passt bei der ersten Quelle keine Version, ist die nächste an der Reihe.
        </span>
      </label>
      <label className="block">
        Audioformat
        <select
          className="field mt-1"
          value={form.audio_format}
          onChange={(event) => change({ audio_format: event.target.value as Settings['audio_format'] })}
        >
          <option value="auto">Automatisch nach Browser</option>
          <option value="opus">Opus (Chrome, Firefox)</option>
          <option value="aac">AAC (Safari)</option>
        </select>
      </label>
      <label className="block">
        Titel im Voraus laden
        <input
          type="number"
          className="field mt-1"
          min={0}
          max={10}
          required
          value={form.prefetch_count}
          onChange={(event) => change({ prefetch_count: event.target.valueAsNumber || 0 })}
        />
      </label>
      {isAdmin && (
        <>
          <label className="block">
            Cookie-Datei
            <input
              className="field mt-1"
              value={form.cookies_path}
              placeholder="cookies.txt"
              onChange={(event) => change({ cookies_path: event.target.value })}
            />
            <span className="mt-1 block text-sm text-mist">
              Dateiname im Ordner „cookies“ auf dem Server. Hilft, wenn YouTube Downloads blockiert.
            </span>
          </label>
          <label className="block">
            Proxy
            <input
              className="field mt-1"
              value={form.proxy}
              placeholder="socks5://host:1080"
              onChange={(event) => change({ proxy: event.target.value })}
            />
            <span className="mt-1 block text-sm text-mist">Cookie-Datei und Proxy gelten für alle Nutzer.</span>
          </label>
        </>
      )}
      <button type="submit" className="btn btn-primary" disabled={save.isPending}>
        Speichern
      </button>
    </form>
  );
}

const SHORTCUTS = [
  ['Leertaste', 'Abspielen oder pausieren'],
  ['← →', '10 Sekunden zurück oder vor'],
  ['↑ ↓', 'Lautstärke'],
  ['F', 'Lieblingssong'],
  ['/', 'Suche'],
];

export function SettingsPage() {
  const { user } = useAuth();
  const { data, error, refetch } = useSettings();
  return (
    <div className="max-w-xl">
      <h1 className="mb-6 text-3xl font-bold">Einstellungen</h1>
      {user?.spotify_available && <SpotifyAccount />}
      <section className="mb-10">
        <h2 className="mb-4 text-xl font-semibold">Wiedergabe</h2>
        {error ? (
          <Failure error={error} retry={refetch} />
        ) : data ? (
          <PlaybackForm initial={data} isAdmin={user?.role === 'admin'} />
        ) : (
          <div role="status" aria-label="Wird geladen" className="space-y-5">
            {[0, 1, 2, 3].map((row) => (
              <div key={row} className="skeleton h-16" />
            ))}
          </div>
        )}
      </section>
      <section className="hidden md:block">
        <h2 className="mb-3 text-xl font-semibold">Tastatur</h2>
        <dl className="grid grid-cols-[7rem_1fr] gap-y-2">
          {SHORTCUTS.map(([key, action]) => (
            <div key={key} className="contents">
              <dt>
                <kbd className="rounded border border-line bg-raised px-2 py-0.5 font-sans text-sm">{key}</kbd>
              </dt>
              <dd className="text-mist">{action}</dd>
            </div>
          ))}
        </dl>
      </section>
    </div>
  );
}
