import { useState, type FormEvent } from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { errorMessage } from '../lib/api';
import { rememberedPath } from '../lib/returnTo';
import { hasAccounts, requestPasswordReset, setPassword as storePassword, signUp } from '../lib/session';

type Mode = 'login' | 'signup' | 'forgot' | 'recover';

const TEXTS: Record<Mode, { intro: string; submit: string }> = {
  login: { intro: 'Melde dich an, um weiterzuhören.', submit: 'Anmelden' },
  signup: { intro: 'Leg dir ein Konto an. Danach brauchst du noch deine Einladung.', submit: 'Konto anlegen' },
  forgot: { intro: 'Du bekommst einen Link, mit dem du ein neues Passwort wählst.', submit: 'Link schicken' },
  recover: { intro: 'Wähle ein neues Passwort.', submit: 'Speichern' },
};

export function LoginPage() {
  const { signedOut, recovering, signIn, enter } = useAuth();
  const [chosen, setMode] = useState<Mode>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!signedOut && !recovering) return <Navigate to={rememberedPath()} replace />;
  const mode = recovering ? 'recover' : chosen;
  const accounts = hasAccounts();

  const change = (next: Mode) => {
    setMode(next);
    setError(null);
    setNotice(null);
  };

  const run = async () => {
    switch (mode) {
      case 'login':
        return signIn(email, password);
      case 'signup':
        if (await signUp(email, password)) return enter();
        setMode('login');
        return setNotice('Fast geschafft: Öffne den Link in der E-Mail, die wir dir geschickt haben.');
      case 'forgot':
        await requestPasswordReset(email);
        return setNotice('Falls es ein Konto mit dieser Adresse gibt, ist der Link unterwegs.');
      case 'recover':
        await storePassword(password);
        return enter();
    }
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await run();
    } catch (failure) {
      setError(errorMessage(failure));
    }
    setBusy(false);
  };

  return (
    <main className="flex min-h-dvh items-center justify-center p-5">
      <form onSubmit={submit} className="w-full max-w-sm">
        <img src="/icon.svg" alt="" className="mb-5 h-14 w-14" />
        <h1 className="text-3xl font-bold">Dulidan Music</h1>
        <p className="mb-6 mt-1 text-mist">{TEXTS[mode].intro}</p>
        {accounts && mode !== 'recover' && (
          <label className="mb-4 block text-sm">
            E-Mail
            <input
              type="email"
              required
              className="field mt-1"
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </label>
        )}
        {accounts && mode !== 'forgot' && (
          <label className="mb-5 block text-sm">
            {mode === 'recover' ? 'Neues Passwort' : 'Passwort'}
            <input
              type="password"
              required
              minLength={mode === 'login' ? undefined : 8}
              className="field mt-1"
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </label>
        )}
        {error && (
          <p role="alert" className="mb-4 text-sm text-alert">
            {error}
          </p>
        )}
        {notice && (
          <p role="status" className="mb-4 text-sm">
            {notice}
          </p>
        )}
        <button type="submit" className="btn btn-primary w-full" disabled={busy}>
          {TEXTS[mode].submit}
        </button>
        {accounts && mode !== 'recover' && (
          <div className="mt-4 flex flex-wrap justify-between gap-x-4 text-sm">
            <button
              type="button"
              className="min-h-11 text-accent underline"
              onClick={() => change(mode === 'login' ? 'signup' : 'login')}
            >
              {mode === 'login' ? 'Konto anlegen' : 'Zur Anmeldung'}
            </button>
            {mode === 'login' && (
              <button type="button" className="min-h-11 text-mist underline" onClick={() => change('forgot')}>
                Passwort vergessen?
              </button>
            )}
          </div>
        )}
      </form>
    </main>
  );
}
