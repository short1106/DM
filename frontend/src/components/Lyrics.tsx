import { MicVocal } from 'lucide-react';
import {
  Fragment,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type AnimationEvent,
  type CSSProperties,
} from 'react';
import { create } from 'zustand';
import { songLines, type SungLine } from '../lib/lyrics';
import { lessMotion } from '../lib/motion';
import { useLyrics } from '../lib/queries';
import type { Track } from '../lib/types';
import { audioTime, usePlayer } from '../player/store';
import { Mark } from './Logo';
import { Failure } from './Status';
import { Vinyl } from './Vinyl';

const useView = create(() => ({ open: false }));
export const useLyricsOpen = () => useView((s) => s.open);

/** How far a recording may differ in length for the times to still fit. */
const TOLERANCE = 3;
/** Whoever scrolls wants to read, so the text stays where it is for a while. */
const READING_MS = 5000;
const REST_SIGNS = 3;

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

const share = (from: number, to: number, now: number) => Math.min(1, Math.max(0, (now - from) / (to - from || 1)));

/** Fills the words with light as they are sung. During a rest the play signs count down to the next line. */
function CurrentLine({ line }: { line: SungLine }) {
  const ref = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const parts = [...(ref.current?.children ?? [])] as HTMLElement[];
    if (lessMotion()) return;
    let frame = 0;
    const draw = () => {
      const now = audioTime();
      parts.forEach((part, index) => {
        const word = line.words[index];
        const third = (line.end - line.time) / REST_SIGNS;
        const lit = word
          ? share(word.start, word.end, now)
          : share(line.time + index * third, line.time + (index + 1) * third, now);
        part.style.setProperty('--lit', String(lit));
      });
      frame = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(frame);
  }, [line]);
  return (
    <span ref={ref} className="sung">
      <LineContent line={line} />
    </span>
  );
}

function LineContent({ line }: { line: SungLine }) {
  if (!line.words.length)
    return Array.from({ length: REST_SIGNS }, (_, index) => <Mark key={index} plain className="rest-sign" />);
  return line.words.map((word, index) => (
    <Fragment key={index}>
      <span className="word">{word.text}</span>{' '}
    </Fragment>
  ));
}

function SyncedLines({ lines }: { lines: SungLine[] }) {
  const locked = usePlayer((s) => s.jam !== null && !s.jam.can_control);
  const active = usePlayer((s) => lines.findLastIndex((line) => line.time <= s.currentTime + 0.2));
  const list = useRef<HTMLUListElement>(null);
  const shown = useRef(-1);
  const [reading, setReading] = useState(false);
  const timer = useRef(0);
  const read = () => {
    setReading(true);
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setReading(false), READING_MS);
  };
  useEffect(() => () => clearTimeout(timer.current), []);

  useLayoutEffect(() => {
    const box = list.current;
    const current = Math.max(active, 0);
    const line = box?.children[current] as HTMLElement | undefined;
    if (!box || !line || reading) return;
    const before = box.scrollTop;
    box.scrollTop = line.offsetTop - box.clientHeight * 0.4 + line.offsetHeight / 2;
    const moved = box.scrollTop - before;
    const first = shown.current < 0;
    shown.current = current;
    if (lessMotion() || first || !moved) return;
    // The box has already jumped. Every line now glides from its old place, the lower ones a little later.
    [...box.children].forEach((child, index) => {
      const distance = index - current;
      if (Math.abs(distance) > 8) return;
      child.animate([{ transform: `translateY(${moved}px)` }, { transform: 'none' }], {
        duration: 650,
        delay: Math.max(0, distance + 1) * 45,
        easing: 'cubic-bezier(0.25, 0.9, 0.3, 1)',
        fill: 'backwards',
        // So that a line that is still on its way carries on smoothly.
        composite: 'add',
      });
    });
  }, [active, reading]);

  return (
    <ul
      ref={list}
      onWheel={read}
      onTouchMove={read}
      data-reading={reading}
      className="lyrics lyrics-synced relative h-full overflow-y-auto"
    >
      {lines.map((line, index) => (
        <li key={index} style={{ '--away': Math.min(Math.abs(index - active), 6) } as CSSProperties}>
          <button
            type="button"
            disabled={locked}
            aria-current={index === active || undefined}
            aria-label={line.words.length ? undefined : 'Ohne Gesang'}
            onClick={() => {
              clearTimeout(timer.current);
              setReading(false);
              usePlayer.getState().seek(line.time);
            }}
            className="lyric block w-full py-2 text-left font-display text-[1.7rem] font-extrabold leading-[1.15] tracking-tight"
          >
            {index === active ? <CurrentLine line={line} /> : <LineContent line={line} />}
          </button>
        </li>
      ))}
    </ul>
  );
}

function LyricsView({ track }: { track: Track }) {
  const { data, error, isPending, refetch } = useLyrics(track.id);
  const duration = usePlayer((s) => s.duration);
  const fits = Math.abs(duration - track.duration_ms / 1000) <= TOLERANCE;

  const lines = useMemo(() => songLines(data?.lines ?? [], duration), [data, duration]);

  let content;
  if (isPending) content = <p className="text-mist">Songtext wird gesucht …</p>;
  else if (error) content = <Failure error={error} retry={refetch} />;
  else if (!data) content = <p className="text-mist">Zu diesem Titel gibt es keinen Songtext.</p>;
  else if (data.instrumental) content = <p className="text-mist">Dieser Titel hat keinen Gesang.</p>;
  else if (data.synced && fits) content = <SyncedLines key={track.id} lines={lines} />;
  else
    content = (
      <div key={track.id} className="lyrics h-full overflow-y-auto py-8 text-lg font-semibold leading-relaxed">
        {data.lines.map((line, index) => (
          <p key={index} className="min-h-[1em]">
            {line.text}
          </p>
        ))}
      </div>
    );
  return content;
}

/**
 * The record with the lyrics in front of it. The record does not leave for them, it grows and moves
 * back, and turns on behind the text. `size` is that of the record, `className` that of the stage.
 */
export function RecordStage({ track, size, className = '' }: { track: Track | undefined; size: string; className?: string }) {
  const open = useLyricsOpen() && !!track;
  // The text stays until it has faded out.
  const [mounted, setMounted] = useState(open);
  if (open && !mounted) setMounted(true);
  const left = (event: AnimationEvent) => {
    if (!open && event.target === event.currentTarget) setMounted(false);
  };
  return (
    <div data-lyrics={open} className={`stage relative flex w-full items-center justify-center ${className}`}>
      <Vinyl url={track?.cover_url} className={`stage-record ${size}`} />
      {track && mounted && (open || !lessMotion()) && (
        <section aria-label="Songtext" className="stage-text absolute inset-0" onAnimationEnd={left}>
          <LyricsView track={track} />
        </section>
      )}
    </div>
  );
}
