import { Eye, EyeOff, LoaderCircle } from 'lucide-react';
import { useId, useState, type FormEvent, type InputHTMLAttributes, type ReactNode } from 'react';
import { Link, Navigate } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { MIN_PASSWORD_LENGTH } from '../auth/session';
import { Logo } from '../components/Logo';
import { Failure } from '../components/Status';
import { Turntable } from '../components/Turntable';
import { errorMessage } from '../lib/api';
import { rememberedPath } from '../lib/returnTo';

/** The form next to a record player, which looks in from above on phones. */
function Frame({ children, busy = false, typed = 0 }: { children: ReactNode; busy?: boolean; typed?: number }) {
  return (
    <div className="flex min-h-dvh flex-col lg:flex-row">
      <div className="turntable-light relative h-[clamp(130px,22dvh,190px)] shrink-0 overflow-hidden lg:hidden">
        <Turntable playing={busy} steps={typed} className="!absolute bottom-7 left-1/2 w-[300px] -translate-x-1/2" />
      </div>
      <main className="flex min-w-0 flex-1 justify-center px-6 pb-10 pt-8 lg:items-center lg:pt-10">
        <div className="rise w-full max-w-sm">
          <Logo className="mb-8 text-3xl lg:mb-12" />
          {children}
        </div>
      </main>
      <div className="turntable-light sticky top-0 hidden h-dvh flex-1 items-center justify-center overflow-hidden lg:flex">
        <Turntable playing={busy} steps={typed} className="w-[min(74%,72vh)]" />
      </div>
    </div>
  );
}

function Field({ label, hint, ...input }: { label: string; hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-sm font-medium">
        {label}
      </label>
      <input id={id} className="field !min-h-12" aria-describedby={hint ? `${id}-hint` : undefined} {...input} />
      {hint && (
        <p id={`${id}-hint`} className="mt-1.5 text-sm text-mist">
          {hint}
        </p>
      )}
    </div>
  );
}

function PasswordField({ hint, ...input }: { hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  const [visible, setVisible] = useState(false);
  const Icon = visible ? EyeOff : Eye;
  return (
    <div className="relative">
      <Field label="Passwort" hint={hint} {...input} type={visible ? 'text' : 'password'} style={{ paddingRight: 52 }} />
      <button
        type="button"
        className="icon-btn absolute right-1 top-[30px]"
        onClick={() => setVisible(!visible)}
        aria-label={visible ? 'Passwort verbergen' : 'Passwort anzeigen'}
      >
        <Icon size={20} />
      </button>
    </div>
  );
}

function Submit({ busy, busyLabel, children }: { busy: boolean; busyLabel: string; children: ReactNode }) {
  return (
    <button type="submit" className="btn btn-play min-h-12 w-full text-base" disabled={busy}>
      {busy ? (
        <>
          <LoaderCircle size={18} className="animate-spin" aria-hidden /> {busyLabel}
        </>
      ) : (
        children
      )}
    </button>
  );
}

const Problem = ({ text }: { text: string | null }) =>
  text && (
    <p role="alert" className="skip text-sm text-alert">
      {text}
    </p>
  );

/** Runs a form action and keeps track of its state. */
function useAction(action: () => Promise<unknown>) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (failure) {
      setError(errorMessage(failure));
    }
    setBusy(false);
  };
  return { error, busy, submit };
}

/** What stands in for the form as long as it is not clear whether this server has accounts. */
function Waiting() {
  const { configError, loadConfig } = useAuth();
  return <Frame>{configError && <Failure error={new Error(configError)} retry={loadConfig} />}</Frame>;
}

const linkClass = 'font-semibold text-chalk underline underline-offset-4';

export function LoginPage() {
  const { signedOut, accounts, signIn, enter } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const { error, busy, submit } = useAction(() => (accounts ? signIn(email, password) : enter()));

  if (accounts === null) return <Waiting />;
  if (!signedOut) return <Navigate to={rememberedPath()} replace />;
  return (
    <Frame busy={busy} typed={email.length + password.length}>
      <h1 className="page-title">{accounts ? 'Anmelden' : 'Willkommen zurück'}</h1>
      {accounts && <p className="mt-3 text-mist">Mit deinem Dulidan-Konto, es gilt für alle Dulidan-Apps.</p>}
      <form onSubmit={submit} className="mt-8 space-y-5">
        {accounts && (
          <>
            <Field
              label="E-Mail"
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
            <PasswordField
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </>
        )}
        <Problem text={error} />
        <Submit busy={busy} busyLabel="Wird angemeldet …">
          {accounts ? 'Anmelden' : 'Öffnen'}
        </Submit>
      </form>
      {accounts && (
        <p className="mt-8 text-mist">
          Noch kein Konto?{' '}
          <Link to="/registrieren" className={linkClass}>
            Konto erstellen
          </Link>
        </p>
      )}
    </Frame>
  );
}

export function RegisterPage() {
  const { signedOut, accounts, signUp } = useAuth();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState(false);
  const { error, busy, submit } = useAction(async () => {
    if (password.normalize('NFC').length < MIN_PASSWORD_LENGTH) {
      throw new Error(`Das Passwort braucht mindestens ${MIN_PASSWORD_LENGTH} Zeichen.`);
    }
    setConfirm(!(await signUp(email, password, name)));
  });

  if (accounts === null) return <Waiting />;
  if (!signedOut) return <Navigate to={rememberedPath()} replace />;
  if (!accounts) return <Navigate to="/login" replace />;
  if (confirm) {
    return (
      <Frame>
        <h1 className="page-title">Fast fertig</h1>
        <p role="status" className="mt-4 break-words text-mist">
          Wir haben eine Mail an <strong className="text-chalk">{email.trim()}</strong> geschickt. Tippe dort auf den
          Link und melde dich danach hier an.
        </p>
        <Link to="/login" className="btn btn-primary mt-8 min-h-12 w-full text-base">
          Zur Anmeldung
        </Link>
      </Frame>
    );
  }
  return (
    <Frame busy={busy} typed={name.length + email.length + password.length}>
      <h1 className="page-title">Konto erstellen</h1>
      <p className="mt-3 text-mist">Ein Dulidan-Konto für alle Dulidan-Apps.</p>
      <form onSubmit={submit} className="mt-8 space-y-5">
        <Field
          label="Name"
          autoComplete="name"
          required
          maxLength={60}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <Field
          label="E-Mail"
          type="email"
          autoComplete="username"
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <PasswordField
          autoComplete="new-password"
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          hint={`Mindestens ${MIN_PASSWORD_LENGTH} Zeichen. Merk es dir gut, es lässt sich nicht zurücksetzen: Passwort vergessen heißt gespeicherte Daten weg.`}
        />
        <Problem text={error} />
        <Submit busy={busy} busyLabel="Konto wird erstellt …">
          Konto erstellen
        </Submit>
      </form>
      <p className="mt-8 text-mist">
        Schon ein Konto?{' '}
        <Link to="/login" className={linkClass}>
          Anmelden
        </Link>
      </p>
    </Frame>
  );
}
