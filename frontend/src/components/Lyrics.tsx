import { MicVocal } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { create } from 'zustand';
import { lessMotion } from '../lib/motion';
import { useLyrics } from '../lib/queries';
import type { LyricLine, Track } from '../lib/types';
import { usePlayer } from '../player/store';
import { Failure } from './Status';

const useView = create(() => ({ open: false }));
export const useLyricsOpen = () => useView((s) => s.open);

/** How far a recording may differ in length for the times to still fit. */
const TOLERANCE = 3;
/** Whoever scrolls wants to read, so the text stays where it is for a while. */
const READING_MS = 5000;

export function LyricsButton({ className = '' }: { className?: string }) {
  const open = useLyricsOpen();
  return (
    <button
      type="button"
      className={`icon-btn ${open ? 'bg-white/15 !text-chalk' : ''} ${className}`}
      onClick={() => useView.setState({ open: !open })}
      aria-pressed={open}
      aria-label="Songtext"
    >
      <MicVocal size={22} />
    </button>
  );
}

function SyncedLines({ lines }: { lines: LyricLine[] }) {
  const locked = usePlayer((s) => s.jam !== null && !s.jam.can_control);
  const active = usePlayer((s) => lines.findLastIndex((line) => (line.time ?? 0) <= s.currentTime + 0.2));
  const list = useRef<HTMLUListElement>(null);
  const readingUntil = useRef(0);
  const reading = () => (readingUntil.current = Date.now() + READING_MS);

  useEffect(() => {
    const box = list.current;
    const line = box?.children[Math.max(active, 0)] as HTMLElement | undefined;
    if (!box || !line || Date.now() < readingUntil.current) return;
    // Only this box scrolls, `scrollIntoView` would move the page as well.
    const top = line.offsetTop - (box.clientHeight - line.offsetHeight) / 2;
    box.scrollTo({ top, behavior: lessMotion() ? 'auto' : 'smooth' });
  }, [active]);

  return (
    <ul ref={list} onWheel={reading} onTouchMove={reading} className="lyrics relative h-full overflow-y-auto py-6">
      {lines.map((line, index) => (
        <li key={index}>
          <button
            type="button"
            disabled={locked}
            aria-current={index === active || undefined}
            onClick={() => {
              readingUntil.current = 0;
              usePlayer.getState().seek(line.time ?? 0);
            }}
            className={`block w-full py-1.5 text-left font-display text-2xl font-bold leading-tight transition-colors ${
              index === active ? 'text-chalk' : 'text-chalk/40 enabled:hover:text-chalk/70'
            }`}
          >
            {line.text || '♪'}
          </button>
        </li>
      ))}
    </ul>
  );
}

export function LyricsView({ track, className = '' }: { track: Track; className?: string }) {
  const { data, error, isPending, refetch } = useLyrics(track.id);
  const duration = usePlayer((s) => s.duration);
  const fits = Math.abs(duration - track.duration_ms / 1000) <= TOLERANCE;

  let content;
  if (isPending) content = <p className="text-mist">Songtext wird gesucht …</p>;
  else if (error) content = <Failure error={error} retry={refetch} />;
  else if (!data) content = <p className="text-mist">Zu diesem Titel gibt es keinen Songtext.</p>;
  else if (data.instrumental) content = <p className="text-mist">Dieser Titel hat keinen Gesang.</p>;
  else if (data.synced && fits) content = <SyncedLines key={track.id} lines={data.lines} />;
  else
    content = (
      <div key={track.id} className="lyrics h-full overflow-y-auto py-6 text-lg font-semibold leading-relaxed">
        {data.lines.map((line, index) => (
          <p key={index} className="min-h-[1em]">
            {line.text}
          </p>
        ))}
      </div>
    );
  return (
    <section aria-label="Songtext" className={`min-h-0 w-full ${className}`}>
      {content}
    </section>
  );
}
