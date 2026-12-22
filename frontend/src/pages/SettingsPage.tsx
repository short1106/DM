import { useMutation } from '@tanstack/react-query';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { CookieCheckButton, CookieLoginDialog } from '../components/CookieLogin';
import { Failure } from '../components/Status';
import { api } from '../lib/api';
import { isInstalled, useInstall } from '../lib/install';
import { keys, queryClient, useSettings } from '../lib/queries';
import { toast } from '../lib/toast';
import type { Settings } from '../lib/types';

function installHint(): string {
  if (!window.isSecureContext) return 'Das geht nur über die Adresse mit https.';
  // iPads pretend to be a Mac.
  if (/iPhone|iPad/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1)) {
    return 'Öffne diese Seite in Safari, tippe auf „Teilen“ und dann auf „Zum Home-Bildschirm“.';
  }
  if (/Android/.test(navigator.userAgent)) return 'Öffne diese Seite in Chrome, tippe auf das Menü ⋮ und dann auf „App installieren“.';
  return 'Öffne diese Seite in Chrome oder Edge und klicke rechts in der Adresszeile auf das Installieren-Symbol.';
}

function InstallApp() {
  const install = useInstall();
  if (isInstalled()) return null;
  return (
    <section className="mb-10">
      <h2 className="text-xl font-semibold">Als App installieren</h2>
      <p className="mb-4 mt-1 text-mist">
        Mit eigenem Symbol und Fenster, auf dem Handy und am Computer. {!install && installHint()}
      </p>
      {install && (
        <button type="button" className="btn btn-primary" onClick={install}>
          App installieren
        </button>
      )}
    </section>
  );
}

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

function CookieHelp() {
  const [params] = useSearchParams();
  const wanted = params.get('hilfe') === 'cookies';
  const [login, setLogin] = useState(false);
  const ref = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (wanted) ref.current?.scrollIntoView({ block: 'start' });
  }, [wanted]);
  return (
    <details ref={ref} open={wanted} className="rounded-lg border border-line px-4 py-3">
      <summary className="cursor-pointer font-medium">YouTube-Cookies einrichten oder erneuern</summary>
      <div className="mt-3 space-y-4 text-sm text-mist">
        <div>
          <h3 className="font-semibold text-chalk">Automatisch (empfohlen)</h3>
          <p className="mt-1">
            Du meldest dich einmal an. Danach besucht der Server regelmäßig YouTube, damit die Anmeldung gültig bleibt.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button type="button" className="btn" onClick={() => setLogin(true)}>
              Bei YouTube anmelden
            </button>
            <CookieCheckButton />
          </div>
          {login && <CookieLoginDialog onClose={() => setLogin(false)} />}
        </div>
        <div>
          <h3 className="font-semibold text-chalk">Von Hand mit cookies.txt</h3>
          <ol className="mt-1 list-decimal space-y-1 pl-5">
            <li>Melde dich in einem privaten Fenster bei YouTube an und öffne im selben Tab youtube.com/robots.txt.</li>
            <li>Exportiere die Cookies, zum Beispiel mit „Get cookies.txt LOCALLY“, und schließe das Fenster sofort.</li>
            <li>Lege die Datei als „cookies.txt“ in den Ordner „cookies“ auf dem Server und trage den Namen unten ein.</li>
          </ol>
          <p className="mt-1">Zum Erneuern ersetzt du die Datei.</p>
        </div>
        <p>Die Cookies geben vollen Zugriff auf das Konto, nimm deshalb ein Zweitkonto.</p>
      </div>
    </details>
  );
}

const CHAINS = [
  { value: 'youtube,soundcloud,deezer_preview', label: 'YouTube, dann SoundCloud, sonst Vorschau' },
  { value: 'soundcloud,youtube,deezer_preview', label: 'SoundCloud, dann YouTube, sonst Vorschau' },
  { value: 'youtube,deezer_preview', label: 'YouTube, sonst Vorschau' },
  { value: 'youtube,soundcloud', label: 'YouTube, dann SoundCloud, nie eine Vorschau' },
];

function PlaybackForm({ initial, isAdmin }: { initial: Settings; isAdmin: boolean }) {
  const [form, setForm] = useState(initial);
  const save = useMutation({
    mutationFn: () => {
      const { cookies_browser, cookies_path, proxy, ...personal } = form;
      return api.put<Settings>('/settings', isAdmin ? { ...personal, cookies_browser, cookies_path, proxy } : personal);
    },
    onSuccess: (settings) => {
      queryClient.setQueryData(keys.settings, settings);
      void queryClient.invalidateQueries({ queryKey: keys.sources });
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
          {!CHAINS.some((chain) => chain.value === initial.audio_chain) && (
            <option value={initial.audio_chain}>Eigene Reihenfolge ({initial.audio_chain})</option>
          )}
          {CHAINS.map((chain) => (
            <option key={chain.value} value={chain.value}>
              {chain.label}
            </option>
          ))}
        </select>
        <span className="mt-1 block text-sm text-mist">
          Passt bei der ersten Quelle keine Version, ist die nächste an der Reihe. Die Vorschau dauert 30 Sekunden.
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
          <CookieHelp />
          <label className="block">
            Browser-Profil für Cookies
            <input
              className="field mt-1"
              value={form.cookies_browser}
              placeholder="Eigenes Profil der App"
              onChange={(event) => change({ cookies_browser: event.target.value })}
            />
            <span className="mt-1 block text-sm text-mist">
              Leer lassen für das Profil, das die App selbst pflegt. Sonst Browser und Ordner auf dem Server, zum Beispiel
              „firefox:/pfad/zum/profil“.
            </span>
          </label>
          <label className="block">
            Cookie-Datei
            <input
              className="field mt-1"
              value={form.cookies_path}
              placeholder="cookies.txt"
              onChange={(event) => change({ cookies_path: event.target.value })}
            />
            <span className="mt-1 block text-sm text-mist">
              Dateiname im Ordner „cookies“ auf dem Server. Wird benutzt, wenn das Browser-Profil fehlt oder abgelehnt wird.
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
            <span className="mt-1 block text-sm text-mist">Browser-Profil, Cookie-Datei und Proxy gelten für alle Nutzer.</span>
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
      <h1 className="mb-6 page-title">Einstellungen</h1>
      <InstallApp />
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
