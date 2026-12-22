import { useMutation, useQuery } from '@tanstack/react-query';
import { ExternalLink } from 'lucide-react';
import { useEffect } from 'react';
import { Link } from 'react-router-dom';
import { api, errorMessage } from '../lib/api';
import { keys, queryClient } from '../lib/queries';
import { toast } from '../lib/toast';
import type { CookieCheck, CookieLogin } from '../lib/types';
import { Dialog } from './Dialog';

const LOCAL_NAMES = ['localhost', '127.0.0.1'];
const loginKey = ['cookie-login'];

const refreshSources = () => {
  void queryClient.invalidateQueries({ queryKey: keys.sources });
  void queryClient.invalidateQueries({ queryKey: ['admin'] });
};

/** Loads a piece of audio from YouTube, which also renews the sign-in if that is needed. */
export function CookieCheckButton() {
  const check = useMutation({
    mutationFn: () => api.post<CookieCheck>('/settings/cookies/validate'),
    onSuccess: ({ ok, reason }) => {
      if (ok && !reason) toast('YouTube liefert Audio');
      else toast(reason ?? 'YouTube liefert kein Audio.', 'error');
    },
    onSettled: refreshSources,
  });
  return (
    <button type="button" className="btn" disabled={check.isPending} onClick={() => check.mutate()}>
      {check.isPending ? 'Wird geprüft …' : 'YouTube prüfen'}
    </button>
  );
}

function Window({ url }: { url: string | null }) {
  if (!url) return <p>Auf dem Server hat sich ein Firefox-Fenster geöffnet.</p>;
  if (LOCAL_NAMES.includes(window.location.hostname)) {
    return (
      <a href={url} target="_blank" rel="noreferrer" className="btn btn-primary">
        <ExternalLink size={18} aria-hidden /> Anmeldefenster öffnen
      </a>
    );
  }
  return (
    <div className="space-y-2">
      <p>Das Fenster ist aus Sicherheitsgründen nur auf dem Server selbst erreichbar. Öffne dort diese Adresse:</p>
      <p className="select-all break-all rounded-lg border border-line bg-raised p-3 font-mono text-sm">{url}</p>
      <p className="text-sm text-mist">
        Hat der Server keinen Bildschirm, führe an deinem PC zuerst diesen Befehl aus und öffne die Adresse dann am PC:
      </p>
      <p className="select-all break-all rounded-lg border border-line bg-raised p-3 font-mono text-sm">
        ssh -L {new URL(url).port}:localhost:{new URL(url).port} NAME@{window.location.hostname}
      </p>
    </div>
  );
}

/** Opens the browser on the server and waits until someone has signed in there. */
export function CookieLoginDialog({ onClose }: { onClose: () => void }) {
  const open = useMutation({
    mutationFn: () => api.post<CookieLogin>('/settings/cookies/login'),
    onError: () => undefined,
  });
  const { mutate: start } = open;
  useEffect(() => start(), [start]);

  const { data } = useQuery({
    queryKey: loginKey,
    queryFn: () => api.get<CookieLogin>('/settings/cookies/login'),
    enabled: open.isSuccess,
    refetchInterval: 2000,
    gcTime: 0,
    staleTime: 0,
  });
  const session = data ?? open.data;
  const done = session?.state === 'done';
  useEffect(() => {
    if (!done) return;
    toast('Bei YouTube angemeldet');
    refreshSources();
    onClose();
  }, [done, onClose]);

  const cancel = () => {
    if (session?.state === 'open') void api.delete('/settings/cookies/login').catch(() => undefined);
    onClose();
  };
  const failure = open.error ? errorMessage(open.error) : session?.state === 'failed' ? session.reason : null;
  return (
    <Dialog title="Bei YouTube anmelden" onClose={cancel}>
      {failure ? (
        <div className="space-y-4">
          <p role="alert">{failure}</p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn" disabled={open.isPending} onClick={() => start()}>
              Erneut versuchen
            </button>
            <Link to="/einstellungen?hilfe=cookies" className="btn" onClick={onClose}>
              Andere Wege
            </Link>
          </div>
        </div>
      ) : !session ? (
        <p role="status">Der Browser wird gestartet …</p>
      ) : (
        <div className="space-y-5">
          <Window url={session.url} />
          <ol className="list-decimal space-y-1 pl-5">
            <li>Melde dich dort mit einem Google-Konto an, am besten mit einem Zweitkonto.</li>
            <li>Warte, bis YouTube erscheint. Das Fenster schließt sich dann von selbst.</li>
          </ol>
          <p className="text-sm text-mist">
            Danach hält der Server die Anmeldung selbst frisch. Die Anmeldung gibt vollen Zugriff auf das Konto und
            bleibt auf deinem Server.
          </p>
          <button type="button" className="btn" onClick={cancel}>
            Abbrechen
          </button>
        </div>
      )}
    </Dialog>
  );
}
