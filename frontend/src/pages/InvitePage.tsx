import { useMutation } from '@tanstack/react-query';
import { useState } from 'react';
import { Navigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { Logo } from '../components/Logo';
import { rememberedPath } from '../lib/returnTo';

const PENDING_KEY = 'dulidan.invite';

/** Opened through an invite link. The code survives the detour over the login page. */
export function InvitePage() {
  const { user, signedOut, needsInvite, register, signOut } = useAuth();
  const [params] = useSearchParams();
  const [code, setCode] = useState(() => {
    const linked = params.get('code');
    if (linked) sessionStorage.setItem(PENDING_KEY, linked);
    return linked ?? sessionStorage.getItem(PENDING_KEY) ?? '';
  });
  const submit = useMutation({
    mutationFn: () => register(code),
    onSuccess: () => sessionStorage.removeItem(PENDING_KEY),
    onError: () => undefined,
  });

  if (signedOut) return <Navigate to="/login" replace />;
  if (user && !needsInvite) return <Navigate to={rememberedPath()} replace />;
  return (
    <main className="flex min-h-dvh items-center justify-center p-5">
      <form
        className="w-full max-w-sm"
        onSubmit={(event) => {
          event.preventDefault();
          submit.mutate();
        }}
      >
        <Logo className="mb-8 text-2xl" />
        <h1 className="page-title">Einladung einlösen</h1>
        <p className="mb-6 mt-1 text-mist">
          Dulidan Music ist privat. Den Code bekommst du von der Person, die den Server betreibt.
        </p>
        <label className="mb-5 block text-sm">
          Einladungscode
          <input
            className="field mt-1"
            value={code}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={100}
            onChange={(event) => setCode(event.target.value)}
          />
        </label>
        {submit.error && (
          <p role="alert" className="mb-4 text-sm text-alert">
            {submit.error.message}
          </p>
        )}
        <button type="submit" className="btn btn-primary w-full" disabled={!code.trim() || submit.isPending}>
          Konto anlegen
        </button>
        <button type="button" className="btn mt-3 w-full" onClick={signOut}>
          Abmelden
        </button>
      </form>
    </main>
  );
}
