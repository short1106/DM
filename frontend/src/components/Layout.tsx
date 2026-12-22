import { Library, ListMusic, LogOut, Plus, Search, Settings, ShieldCheck, TriangleAlert, User } from 'lucide-react';
import { useEffect } from 'react';
import { Link, Navigate, NavLink, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { useDegradedSources, usePlaylists } from '../lib/queries';
import { usePlayer } from '../player/store';
import { useShortcuts } from '../player/useShortcuts';
import { Cover } from './Cover';
import { Dialogs, openDialog } from './dialogs';
import { PlayerBar } from './PlayerBar';

const NAVIGATION = [
  { to: '/suche', label: 'Suche', icon: Search },
  { to: '/playlists', label: 'Playlists', icon: Library },
  { to: '/warteschlange', label: 'Warteschlange', icon: ListMusic },
  { to: '/einstellungen', label: 'Einstellungen', icon: Settings },
];

function Sidebar() {
  const { data: playlists } = usePlaylists();
  const link = ({ isActive }: { isActive: boolean }) =>
    `flex min-h-10 items-center gap-3 rounded-lg px-3 text-sm font-medium hover:bg-raised ${
      isActive ? 'bg-raised text-chalk' : 'text-mist'
    }`;
  return (
    <aside className="hidden w-64 shrink-0 flex-col border-r border-line bg-panel md:flex">
      <div className="flex items-center gap-3 px-5 py-5">
        <img src="/icon.svg" alt="" className="h-8 w-8" />
        <span className="font-display text-xl font-bold">Dulidan Music</span>
      </div>
      <nav aria-label="Hauptnavigation" className="space-y-1 px-2">
        {NAVIGATION.map(({ to, label, icon: Icon }) => (
          <NavLink key={to} to={to} end className={link}>
            <Icon size={18} aria-hidden /> {label}
          </NavLink>
        ))}
      </nav>
      <div className="mt-5 flex items-center justify-between border-t border-line pl-5 pr-2 pt-3">
        <h2 className="text-sm font-semibold">Deine Playlists</h2>
        <button
          type="button"
          className="icon-btn"
          onClick={() => openDialog({ kind: 'create' })}
          aria-label="Playlist anlegen"
        >
          <Plus size={18} />
        </button>
      </div>
      <nav aria-label="Playlists" className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {playlists?.map((playlist) => (
          <NavLink key={playlist.id} to={`/playlist/${playlist.id}`} className={link}>
            <Cover url={playlist.cover_url} className="h-7 w-7" />
            <span className="truncate">{playlist.name}</span>
          </NavLink>
        ))}
      </nav>
    </aside>
  );
}

function Header() {
  const { user, signOut } = useAuth();
  const name = user?.display_name ?? user?.email ?? 'Konto';
  return (
    <header className="flex items-center justify-between gap-3 px-4 pb-1 pt-[max(0.75rem,env(safe-area-inset-top))] md:justify-end md:px-8">
      <span className="flex items-center gap-2 font-display text-lg font-bold md:hidden">
        <img src="/icon.svg" alt="" className="h-7 w-7" /> Dulidan Music
      </span>
      <div className="flex min-w-0 items-center gap-2">
        <span className="hidden truncate text-sm text-mist sm:block">{name}</span>
        <span
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-line bg-raised text-mist"
          title={name}
        >
          <User size={18} aria-hidden />
        </span>
        {user?.role === 'admin' && (
          <Link to="/admin" className="icon-btn" aria-label="Verwaltung" title="Verwaltung">
            <ShieldCheck size={18} />
          </Link>
        )}
        <button type="button" className="icon-btn" onClick={signOut} aria-label="Abmelden" title="Abmelden">
          <LogOut size={18} />
        </button>
      </div>
    </header>
  );
}

function SourceBanner() {
  const degraded = useDegradedSources();
  if (!degraded.length) return null;
  const names = new Intl.ListFormat('de').format(degraded.map((source) => source.label));
  const minutes = Math.max(1, Math.ceil(Math.max(...degraded.map((source) => source.retry_in)) / 60));
  return (
    <p role="status" className="flex items-center gap-3 border-b border-line bg-raised px-4 py-2 text-sm md:px-8">
      <TriangleAlert size={16} className="shrink-0 text-accent" aria-hidden />
      <span>
        {names} {degraded.length > 1 ? 'sind' : 'ist'} gerade gestört. Nächster Versuch in{' '}
        {minutes === 1 ? 'einer Minute' : `${minutes} Minuten`}, bereits geladene Titel laufen weiter.
      </span>
    </p>
  );
}

function BottomNavigation() {
  return (
    <nav
      aria-label="Hauptnavigation"
      className="grid grid-cols-4 border-t border-line bg-panel pb-[env(safe-area-inset-bottom)] md:hidden"
    >
      {NAVIGATION.map(({ to, label, icon: Icon }) => (
        <NavLink
          key={to}
          to={to}
          className={({ isActive }) =>
            `flex min-h-14 flex-col items-center justify-center gap-1 text-[11px] font-medium ${
              isActive ? 'text-accent' : 'text-mist'
            }`
          }
        >
          <Icon size={20} aria-hidden /> {label}
        </NavLink>
      ))}
    </nav>
  );
}

export function Layout() {
  const { signedOut, needsInvite } = useAuth();
  const { pathname } = useLocation();
  useShortcuts();

  useEffect(() => {
    // Without the server there is nothing to restore, the pages show the error.
    if (!signedOut && !needsInvite) usePlayer.getState().restore().catch(() => undefined);
  }, [signedOut, needsInvite]);

  if (signedOut) return <Navigate to="/login" replace />;
  if (needsInvite) return <Navigate to="/einladung" replace />;
  return (
    <div className="flex h-dvh flex-col">
      <div className="flex min-h-0 flex-1">
        <Sidebar />
        <div className="flex min-w-0 flex-1 flex-col">
          <SourceBanner />
          <Header />
          <main key={pathname} className="min-h-0 flex-1 overflow-y-auto px-4 pb-8 pt-3 md:px-8">
            <Outlet />
          </main>
        </div>
      </div>
      <PlayerBar />
      <BottomNavigation />
      <Dialogs />
    </div>
  );
}
