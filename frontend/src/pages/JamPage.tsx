import { useMutation, useQuery } from '@tanstack/react-query';
import { Copy, Crown, Radio, Share2, User } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Failure } from '../components/Status';
import { api, errorMessage } from '../lib/api';
import { forgetPath } from '../lib/returnTo';
import { toast } from '../lib/toast';
import type { Jam, JamInvitation } from '../lib/types';
import { joinJam, leaveJam, startJam } from '../player/jam';
import { usePlayer } from '../player/store';

const showError = (error: Error) => toast(errorMessage(error), 'error');

function Start() {
  const navigate = useNavigate();
  const [code, setCode] = useState('');
  const start = useMutation({ mutationFn: startJam, onError: showError });
  return (
    <div className="max-w-xl">
      <h1 className="text-3xl font-bold">Jam</h1>
      <p className="mb-6 mt-2 text-mist">
        Hört zusammen dieselbe Musik, jeder auf seinem Gerät und alle an derselben Stelle. Die Warteschlange gehört
        euch gemeinsam.
      </p>
      <button type="button" className="btn btn-primary" disabled={start.isPending} onClick={() => start.mutate()}>
        <Radio size={18} aria-hidden /> Jam starten
      </button>
      <form
        className="mt-8 border-t border-line pt-6"
        onSubmit={(event) => {
          event.preventDefault();
          navigate(`/jam/${encodeURIComponent(code.trim())}`);
        }}
      >
        <label className="block text-sm" htmlFor="jam-code">
          Oder mit einem Code beitreten
        </label>
        <div className="mt-1 flex gap-2">
          <input
            id="jam-code"
            className="field uppercase"
            value={code}
            maxLength={6}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => setCode(event.target.value)}
          />
          <button type="submit" className="btn shrink-0" disabled={code.trim().length !== 6}>
            Weiter
          </button>
        </div>
      </form>
    </div>
  );
}

function Invitation({ code }: { code: string }) {
  const navigate = useNavigate();
  const { data, error, refetch } = useQuery({
    queryKey: ['jam-invitation', code],
    queryFn: () => api.get<JamInvitation>(`/jam/invite/${encodeURIComponent(code)}`),
    retry: false,
    gcTime: 0,
  });
  const join = useMutation({
    mutationFn: () => joinJam(code),
    onSuccess: () => navigate('/jam', { replace: true }),
    onError: showError,
  });
  if (error) return <Failure error={error} retry={refetch} />;
  if (!data) return <p role="status">Der Jam wird gesucht …</p>;
  return (
    <div className="max-w-xl">
      <h1 className="text-3xl font-bold">Jam von {data.host}</h1>
      <p className="mb-6 mt-2 text-mist">
        {data.member_count === 1 ? 'Eine Person hört' : `${data.member_count} Personen hören`} gerade zu. Was bei dir
        läuft, wird durch den Jam ersetzt.
      </p>
      <button type="button" className="btn btn-primary" disabled={join.isPending} onClick={() => join.mutate()}>
        Mithören
      </button>
    </div>
  );
}

function Session({ jam }: { jam: Jam }) {
  const link = `${window.location.origin}/jam/${jam.code}`;
  const leave = useMutation({ mutationFn: leaveJam, onError: showError });
  const change = useMutation({
    mutationFn: (allowed: boolean) => api.patch('/jam', { guests_control: allowed }),
    onError: showError,
  });
  const copy = () =>
    navigator.clipboard
      .writeText(link)
      .then(() => toast('Link kopiert'))
      .catch(() => toast('Kopieren hat nicht geklappt, markiere den Link von Hand.', 'error'));
  // Closing the share sheet is reported as an error, but it is a choice.
  const share = () => navigator.share({ title: 'Jam in Dulidan Music', url: link }).catch(() => undefined);

  return (
    <div className="max-w-xl">
      <h1 className="text-3xl font-bold">Jam läuft</h1>
      <p className="mt-2 text-mist">Schick den Link an alle, die mithören sollen. Sie brauchen ein Konto auf diesem Server.</p>
      <p className="mt-5 font-display text-4xl font-bold tracking-widest text-accent">{jam.code}</p>
      <p className="mt-1 select-all break-all text-sm text-mist">{link}</p>
      <div className="mt-4 flex flex-wrap gap-2">
        {'share' in navigator && (
          <button type="button" className="btn btn-primary" onClick={share}>
            <Share2 size={18} aria-hidden /> Teilen
          </button>
        )}
        {window.isSecureContext && (
          <button type="button" className="btn" onClick={copy}>
            <Copy size={18} aria-hidden /> Link kopieren
          </button>
        )}
        <Link to="/warteschlange" className="btn">
          Warteschlange
        </Link>
      </div>

      <h2 className="mb-2 mt-8 text-xl font-semibold">Dabei ({jam.members.length})</h2>
      <ul className="divide-y divide-line border-y border-line">
        {jam.members.map((member, index) => (
          <li key={index} className="flex min-h-12 items-center gap-3">
            {member.is_host ? (
              <Crown size={18} className="text-accent" aria-label="Hat den Jam gestartet" />
            ) : (
              <User size={18} className="text-mist" aria-hidden />
            )}
            <span className="truncate">
              {member.name}
              {member.is_me && <span className="text-mist"> (du)</span>}
            </span>
          </li>
        ))}
      </ul>

      {jam.is_host ? (
        <label className="mt-5 flex min-h-11 items-center gap-3">
          <input
            type="checkbox"
            className="h-5 w-5 accent-[#ffb238]"
            checked={change.isPending ? change.variables : jam.guests_control}
            disabled={change.isPending}
            onChange={(event) => change.mutate(event.target.checked)}
          />
          Alle dürfen pausieren, springen und umsortieren
        </label>
      ) : (
        !jam.can_control && <p className="mt-5 text-mist">Du kannst Titel hinzufügen. Alles andere steuert die Person mit der Krone.</p>
      )}
      <button type="button" className="btn mt-6" disabled={leave.isPending} onClick={() => leave.mutate()}>
        {jam.is_host ? 'Jam für alle beenden' : 'Jam verlassen'}
      </button>
    </div>
  );
}

export function JamPage() {
  const { code } = useParams();
  const jam = usePlayer((s) => s.jam);
  useEffect(forgetPath, []);
  if (jam && (!code || code.toUpperCase() === jam.code)) return <Session jam={jam} />;
  return code ? <Invitation code={code} /> : <Start />;
}
