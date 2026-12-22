import { useMutation, useQuery } from '@tanstack/react-query';
import { Copy, Plus, RotateCcw, Trash2 } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { useAuth } from '../auth/AuthContext';
import { CookieCheckButton, CookieLoginDialog } from '../components/CookieLogin';
import { Dialog } from '../components/Dialog';
import { Empty, Failure, RowSkeleton } from '../components/Status';
import { api } from '../lib/api';
import { formatBytes, formatDate, formatMoment } from '../lib/format';
import { keys, queryClient } from '../lib/queries';
import { toast } from '../lib/toast';
import type { Account, Heartbeat, Invite, Source, Stats } from '../lib/types';

const adminKeys = { stats: ['admin', 'stats'], invites: ['admin', 'invites'], users: ['admin', 'users'] };
const refresh = () => queryClient.invalidateQueries({ queryKey: ['admin'] });

function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="mb-10">
      <div className="mb-3 flex min-h-10 items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

const HEARTBEAT_MODES = {
  off: 'Ausgeschaltet',
  no_browser: 'Browser nicht installiert, die Cookie-Datei wird benutzt',
  no_profile: 'Noch nicht angemeldet',
  on: 'Noch nicht gelaufen',
};
const HEARTBEAT_RESULTS = { ok: 'Erfolgreich', signed_out: 'Neue Anmeldung nötig', failed: 'Fehlgeschlagen' };

function SignIn({ heartbeat }: { heartbeat: Heartbeat }) {
  const [open, setOpen] = useState(false);
  const { mode, result, reason, last_run, next_run } = heartbeat;
  const facts = [
    ['Letzter Lauf', last_run ? formatMoment(last_run) : '–'],
    ['Ergebnis', result ? HEARTBEAT_RESULTS[result] : HEARTBEAT_MODES[mode]],
    ['Nächster Lauf', next_run ? formatMoment(next_run) : mode === 'off' ? 'Ausgeschaltet' : '–'],
  ];
  return (
    <Section title="YouTube-Anmeldung">
      <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-3">
        {facts.map(([label, value]) => (
          <div key={label}>
            <dt className="text-sm text-mist">{label}</dt>
            <dd className={label === 'Ergebnis' && result && result !== 'ok' ? 'text-alert' : ''}>{value}</dd>
          </div>
        ))}
      </dl>
      {reason && <p className="mt-3 break-words text-sm text-mist">{reason}</p>}
      <div className="mt-4 flex flex-wrap gap-2">
        <button type="button" className="btn" onClick={() => setOpen(true)}>
          {mode === 'no_profile' ? 'Anmelden' : 'Neu anmelden'}
        </button>
        <CookieCheckButton />
      </div>
      {open && <CookieLoginDialog onClose={() => setOpen(false)} />}
    </Section>
  );
}

function Statistics() {
  const { data, error, refetch } = useQuery({
    queryKey: adminKeys.stats,
    queryFn: () => api.get<Stats>('/admin/stats'),
    refetchInterval: 15_000,
    staleTime: 0,
  });
  const reset = useMutation({
    mutationFn: (source: Source) => api.post<Source[]>(`/admin/sources/${source.name}/reset`),
    onSuccess: (sources, source) => {
      queryClient.setQueryData(keys.sources, sources);
      toast(`${source.label} wird wieder verwendet`);
      return refresh();
    },
  });
  if (error) return <Failure error={error} retry={refetch} />;
  if (!data) return <RowSkeleton rows={4} />;

  const share = Math.min(100, (data.cache_bytes / data.cache_max_bytes) * 100);
  const facts = [
    ['Nutzer', data.users],
    ['Downloads gesamt', data.downloads_total],
    ['Letzte 24 Stunden', data.downloads_today],
    ['Gerade aktiv', `${data.downloads_active} von ${data.download_slots}`],
  ];
  return (
    <>
      <Section title="Statistik">
        <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
          {facts.map(([label, value]) => (
            <div key={label}>
              <dt className="text-sm text-mist">{label}</dt>
              <dd className="font-display text-2xl font-semibold tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-5 flex justify-between gap-3 text-sm">
          <span>Cache ({data.cache_files} Dateien)</span>
          <span className="tabular-nums text-mist">
            {formatBytes(data.cache_bytes)} von {formatBytes(data.cache_max_bytes)}
          </span>
        </p>
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-raised" aria-hidden>
          <div className="h-full bg-accent" style={{ width: `${share}%` }} />
        </div>
      </Section>
      {data.heartbeat && <SignIn heartbeat={data.heartbeat} />}
      <Section title="Quellen">
        <ul className="divide-y divide-line border-y border-line">
          {data.sources.map((source) => (
            <li key={source.name} className="flex min-h-14 items-center gap-3 py-2">
              <div className="min-w-0 flex-1">
                <p className="font-medium">{source.label}</p>
                {source.last_error && <p className="break-words text-sm text-mist">{source.last_error}</p>}
              </div>
              <span className={`shrink-0 text-sm ${source.status === 'degraded' ? 'text-alert' : 'text-mist'}`}>
                {source.status === 'degraded' ? `Gestört, noch ${Math.ceil(source.retry_in / 60)} Min.` : 'In Ordnung'}
              </span>
              <button
                type="button"
                className="icon-btn"
                disabled={reset.isPending}
                onClick={() => reset.mutate(source)}
                aria-label={`${source.label} zurücksetzen`}
                title="Zurücksetzen"
              >
                <RotateCcw size={18} />
              </button>
            </li>
          ))}
        </ul>
      </Section>
    </>
  );
}

/** The clipboard is only available on secure origins, elsewhere the link is shown for copying. */
async function copyInvite(code: string, showLink: (link: string) => void) {
  const link = `${window.location.origin}/einladung?code=${encodeURIComponent(code)}`;
  try {
    await navigator.clipboard.writeText(link);
    toast('Einladungslink kopiert');
  } catch {
    showLink(link);
  }
}

function Invites({ accounts }: { accounts: Account[] | undefined }) {
  const { user } = useAuth();
  const [link, setLink] = useState<string | null>(null);
  const { data, error, refetch } = useQuery({
    queryKey: adminKeys.invites,
    queryFn: () => api.get<Invite[]>('/admin/invites'),
    staleTime: 0,
  });
  const create = useMutation({ mutationFn: () => api.post<Invite>('/admin/invites'), onSuccess: refresh });
  const remove = useMutation({
    mutationFn: (code: string) => api.delete(`/admin/invites/${encodeURIComponent(code)}`),
    onSuccess: refresh,
  });
  const nameOf = (id: string | null) => {
    const account = accounts?.find((a) => a.id === id);
    return account?.display_name ?? account?.email ?? 'gelöschtes Konto';
  };

  return (
    <Section
      title="Einladungen"
      action={
        <button type="button" className="btn btn-primary" disabled={create.isPending} onClick={() => create.mutate()}>
          <Plus size={18} aria-hidden /> Einladung anlegen
        </button>
      }
    >
      {user?.auth_provider === 'local' && (
        <p className="mb-3 text-sm text-mist">
          Einladungen wirken erst, wenn die Anmeldung mit Konten eingeschaltet ist. Im lokalen Modus braucht niemand eine.
        </p>
      )}
      {error && <Failure error={error} retry={refetch} />}
      {data?.length === 0 && <Empty title="Keine Einladungen">Jede Einladung lässt genau eine Person herein.</Empty>}
      <ul className={data?.length ? 'divide-y divide-line border-y border-line' : ''}>
        {data?.map((invite) => (
          <li key={invite.code} className="flex min-h-14 items-center gap-1 py-2">
            <div className="min-w-0 flex-1">
              <p className={`truncate font-mono text-sm ${invite.used_at ? 'text-mist line-through' : ''}`}>
                {invite.code}
              </p>
              <p className="text-sm text-mist">
                {invite.used_at
                  ? `Benutzt am ${formatDate(invite.used_at)}: ${nameOf(invite.used_by)}`
                  : `Offen seit ${formatDate(invite.created_at)}`}
              </p>
            </div>
            {!invite.used_at && (
              <button
                type="button"
                className="icon-btn"
                onClick={() => copyInvite(invite.code, setLink)}
                aria-label={`Einladungslink ${invite.code} kopieren`}
                title="Link kopieren"
              >
                <Copy size={18} />
              </button>
            )}
            <button
              type="button"
              className="icon-btn"
              disabled={remove.isPending}
              onClick={() => remove.mutate(invite.code)}
              aria-label={`Einladung ${invite.code} löschen`}
              title="Löschen"
            >
              <Trash2 size={18} />
            </button>
          </li>
        ))}
      </ul>
      {link && (
        <Dialog title="Einladungslink" onClose={() => setLink(null)}>
          <input
            className="field"
            readOnly
            value={link}
            aria-label="Einladungslink"
            onFocus={(event) => event.target.select()}
          />
        </Dialog>
      )}
    </Section>
  );
}

function Accounts({ data, error, retry }: { data: Account[] | undefined; error: unknown; retry: () => void }) {
  const { user } = useAuth();
  const [selected, setSelected] = useState<Account | null>(null);
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/admin/users/${encodeURIComponent(id)}`),
    onSuccess: () => {
      setSelected(null);
      return refresh();
    },
  });
  const nameOf = (account: Account) => account.display_name ?? account.email ?? account.id;
  return (
    <Section title="Nutzer">
      {error ? <Failure error={error} retry={retry} /> : !data && <RowSkeleton rows={3} />}
      <ul className="divide-y divide-line border-y border-line">
        {data?.map((account) => (
          <li key={account.id} className="flex min-h-14 items-center gap-3 py-2">
            <div className="min-w-0 flex-1">
              <p className="truncate font-medium">{nameOf(account)}</p>
              <p className="truncate text-sm text-mist">
                {[account.role === 'admin' ? 'Administrator' : 'Nutzer', account.email, `seit ${formatDate(account.created_at)}`]
                  .filter(Boolean)
                  .join(' · ')}
              </p>
            </div>
            {account.id !== user?.id && account.id !== 'local' && (
              <button
                type="button"
                className="icon-btn"
                onClick={() => setSelected(account)}
                aria-label={`${nameOf(account)} löschen`}
              >
                <Trash2 size={18} />
              </button>
            )}
          </li>
        ))}
      </ul>
      {selected && (
        <Dialog title="Nutzer löschen" onClose={() => setSelected(null)}>
          <p>
            „{nameOf(selected)}“ wird mit allen Playlists und Einstellungen endgültig gelöscht. Für ein neues Konto ist
            wieder eine Einladung nötig.
          </p>
          <div className="mt-5 flex gap-2">
            <button
              type="button"
              className="btn border-alert text-alert"
              disabled={remove.isPending}
              onClick={() => remove.mutate(selected.id)}
            >
              Nutzer löschen
            </button>
            <button type="button" className="btn" onClick={() => setSelected(null)}>
              Abbrechen
            </button>
          </div>
        </Dialog>
      )}
    </Section>
  );
}

export function AdminPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === 'admin';
  const accounts = useQuery({
    queryKey: adminKeys.users,
    queryFn: () => api.get<Account[]>('/admin/users'),
    enabled: isAdmin,
    staleTime: 0,
  });
  if (!user) return <RowSkeleton />;
  if (!isAdmin) return <Empty title="Kein Zugriff">Diese Seite ist Administratoren vorbehalten.</Empty>;
  return (
    <div className="max-w-3xl">
      <h1 className="mb-6 text-3xl font-bold">Verwaltung</h1>
      <Statistics />
      <Invites accounts={accounts.data} />
      <Accounts data={accounts.data} error={accounts.error} retry={accounts.refetch} />
    </div>
  );
}
