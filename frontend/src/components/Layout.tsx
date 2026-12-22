import { Library, ListMusic, LogOut, Plus, Search, Settings, User } from 'lucide-react';
import { useEffect } from 'react';
import { Navigate, NavLink, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { usePlaylists } from '../lib/queries';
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
        <button type="button" className="icon-btn" onClick={signOut} aria-label="Abmelden" title="Abmelden">
          <LogOut size={18} />
        </button>
      </div>
    </header>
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
  const { signedOut } = useAuth();
  const { pathname } = useLocation();
  useShortcuts();

  useEffect(() => {
    // Without the server there is nothing to restore, the pages show the error.
    if (!signedOut) usePlayer.getState().restore().catch(() => undefined);
  }, [signedOut]);

  if (signedOut) return <Navigate to="/login" replace />;
  return (
    <div className="flex h-dvh flex-col">
      <div className="flex min-h-0 flex-1">
        <Sidebar />
        <div className="flex min-w-0 flex-1 flex-col">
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
