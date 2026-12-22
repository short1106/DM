import { useState, type FormEvent } from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { errorMessage } from '../lib/api';

export function LoginPage() {
  const { signedOut, signIn } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!signedOut) return <Navigate to="/suche" replace />;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(email, password);
    } catch (failure) {
      setError(errorMessage(failure));
      setBusy(false);
    }
  };

  return (
    <main className="flex min-h-dvh items-center justify-center p-5">
      <form onSubmit={submit} className="w-full max-w-sm">
        <img src="/icon.svg" alt="" className="mb-5 h-14 w-14" />
        <h1 className="text-3xl font-bold">Dulidan Music</h1>
        <p className="mb-6 mt-1 text-mist">Melde dich an, um weiterzuhören.</p>
        <label className="mb-4 block text-sm">
          E-Mail
          <input
            type="email"
            className="field mt-1"
            autoComplete="username"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </label>
        <label className="mb-5 block text-sm">
          Passwort
          <input
            type="password"
            className="field mt-1"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>
        {error && (
          <p role="alert" className="mb-4 text-sm text-alert">
            {error}
          </p>
        )}
        <button type="submit" className="btn btn-primary w-full" disabled={busy}>
          Anmelden
        </button>
      </form>
    </main>
  );
}
