import { Heart, ListMusic, Upload } from 'lucide-react';
import { useState, type ChangeEvent } from 'react';
import { countTracks } from '../lib/format';
import { useDiscardImport, useImport, useStartImport, useUploadLibrary } from '../lib/queries';
import type { LibraryImport as Import } from '../lib/types';
import { Failure, RowSkeleton } from './Status';

/** Takes favorites and playlists over from a file that Spotify or an export tool has written. */
export function LibraryImport() {
  const { data, error, isPending, refetch } = useImport();
  if (isPending) return <RowSkeleton rows={2} />;
  if (error) return <Failure error={error} retry={refetch} />;
  if (!data) return <ChooseFile />;
  if (data.state === 'ready') return <ChooseLists offer={data} />;
  if (data.state === 'running') return <Progress job={data} />;
  return <Result job={data} />;
}

function ChooseFile() {
  const upload = useUploadLibrary();
  const choose = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    // The same file can be chosen again after a failure.
    event.target.value = '';
    if (file) upload.mutate(file);
  };
  return (
    <>
      <p className="mb-3 text-sm text-mist">
        Hol dir deine Lieder als Datei von Spotify und wähle sie hier aus. Es gibt zwei Wege:
      </p>
      <ul className="mb-4 space-y-3 text-sm">
        <li>
          <strong className="block">Sofort, mit Exportify</strong>
          <span className="text-mist">
            Öffne{' '}
            <a href="https://exportify.app" target="_blank" rel="noreferrer" className="text-accent underline">
              exportify.app
            </a>
            , melde dich mit Spotify an und tippe auf „Export All“ oder bei einer Playlist auf „Export“.
          </span>
        </li>
        <li>
          <strong className="block">Direkt von Spotify, dauert ein paar Tage</strong>
          <span className="text-mist">
            Fordere unter{' '}
            <a
              href="https://www.spotify.com/account/privacy/"
              target="_blank"
              rel="noreferrer"
              className="text-accent underline"
            >
              Datenschutz in deinem Spotify-Konto
            </a>{' '}
            die Kontodaten an. Du bekommst eine E-Mail mit einer ZIP-Datei, in der alles enthalten ist.
          </span>
        </li>
      </ul>
      <label
        className={`btn btn-primary focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 ${
          upload.isPending ? 'pointer-events-none opacity-50' : 'cursor-pointer'
        }`}
      >
        <Upload size={18} aria-hidden /> {upload.isPending ? 'Wird gelesen …' : 'Datei auswählen (ZIP oder CSV)'}
        <input
          type="file"
          accept=".zip,.csv,.json,application/zip,text/csv,application/json"
          className="sr-only"
          disabled={upload.isPending}
          onChange={choose}
        />
      </label>
      {upload.error && (
        <p role="alert" className="mt-3 text-sm text-alert">
          {upload.error.message}
        </p>
      )}
    </>
  );
}

function ChooseLists({ offer }: { offer: Import }) {
  const start = useStartImport();
  const discard = useDiscardImport();
  const [skipped, setSkipped] = useState<ReadonlySet<number>>(new Set());
  const chosen = offer.lists.map((_, index) => index).filter((index) => !skipped.has(index));
  const total = chosen.reduce((sum, index) => sum + offer.lists[index].count, 0);
  const toggle = (index: number) =>
    setSkipped((old) => {
      const next = new Set(old);
      if (!next.delete(index)) next.add(index);
      return next;
    });

  return (
    <>
      <div className="mb-2 flex items-center justify-between gap-3">
        <p className="text-sm text-mist">Was soll übernommen werden?</p>
        <button
          type="button"
          className="text-sm text-accent underline"
          onClick={() => setSkipped(chosen.length ? new Set(offer.lists.keys()) : new Set())}
        >
          {chosen.length ? 'Keine' : 'Alle'}
        </button>
      </div>
      <ul className="-mx-2 max-h-72 overflow-y-auto">
        {offer.lists.map((list, index) => (
          <li key={index}>
            <label className="flex cursor-pointer items-center gap-3 rounded-lg p-2 hover:bg-raised">
              <input
                type="checkbox"
                className="h-5 w-5 shrink-0 accent-accent"
                checked={!skipped.has(index)}
                onChange={() => toggle(index)}
              />
              {list.is_favorites ? (
                <Heart size={18} aria-hidden className="shrink-0 text-accent" />
              ) : (
                <ListMusic size={18} aria-hidden className="shrink-0 text-mist" />
              )}
              <span className="min-w-0 flex-1 truncate">{list.is_favorites ? 'Lieblingssongs' : list.name}</span>
              <span className="text-xs text-mist">{countTracks(list.count)}</span>
            </label>
          </li>
        ))}
      </ul>
      <div className="mt-4 flex flex-wrap gap-2">
        <button
          type="button"
          className="btn btn-primary"
          disabled={!chosen.length || start.isPending}
          onClick={() => start.mutate(chosen)}
        >
          {countTracks(total)} übernehmen
        </button>
        <button type="button" className="btn" disabled={discard.isPending} onClick={() => discard.mutate()}>
          Andere Datei
        </button>
      </div>
    </>
  );
}

function Progress({ job }: { job: Import }) {
  const discard = useDiscardImport();
  return (
    <>
      <p className="mb-2 text-sm" role="status">
        {job.done} von {job.total} Titeln übernommen
      </p>
      <progress className="h-2 w-full accent-accent" max={job.total} value={job.done} aria-label="Fortschritt" />
      <p className="my-3 text-sm text-mist">
        Du kannst dieses Fenster schließen und weiter Musik hören, der Import läuft auf dem Server.
      </p>
      <button type="button" className="btn" disabled={discard.isPending} onClick={() => discard.mutate()}>
        Abbrechen
      </button>
    </>
  );
}

function Result({ job }: { job: Import }) {
  const discard = useDiscardImport();
  return (
    <>
      {job.error && (
        <p role="alert" className="mb-3 text-sm text-alert">
          {job.error} Was fertig war, ist gespeichert.
        </p>
      )}
      <p className="text-sm">
        {job.done} von {job.total} Titeln übernommen.
        {job.favorites > 0 && ` ${countTracks(job.favorites)} in deinen Lieblingssongs.`}
        {job.playlists > 0 && ` ${job.playlists === 1 ? 'Eine Playlist' : `${job.playlists} Playlists`} angelegt oder ergänzt.`}
      </p>
      {job.uncatalogued.length > 0 && (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer">Nicht im Katalog: {countTracks(job.uncatalogued.length)}</summary>
          <p className="mt-2 text-mist">
            Sie sind trotzdem dabei und werden beim Abspielen auf YouTube und SoundCloud gesucht.
          </p>
          <ul className="mt-2 max-h-52 space-y-1 overflow-y-auto text-mist">
            {job.uncatalogued.map((title, index) => (
              <li key={index}>{title}</li>
            ))}
          </ul>
        </details>
      )}
      <button type="button" className="btn mt-4" disabled={discard.isPending} onClick={() => discard.mutate()}>
        Weitere Datei
      </button>
    </>
  );
}
