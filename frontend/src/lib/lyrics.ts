import type { LyricLine } from './types';

export interface SungLine {
  time: number;
  /** When the next line starts. */
  end: number;
  /** Empty while nobody sings. */
  words: Word[];
}

export interface Word {
  text: string;
  start: number;
  end: number;
}

/** Shorter rests need no countdown, the line before simply stays. */
const REST_SECONDS = 4;
/** An estimate, as the lyrics only say when a line starts and not when a word does. */
const SECONDS_PER_LETTER = 0.13;
/** For the breath before the next line. */
const LONGEST_SHARE = 0.88;

function sing(text: string, time: number, end: number): Word[] {
  const parts = text.split(/\s+/).filter(Boolean);
  // Short words take a moment as well.
  const weights = parts.map((part) => part.length + 1.5);
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  const pace = Math.min(SECONDS_PER_LETTER, ((end - time) * LONGEST_SHARE) / total);
  let start = time;
  return parts.map((part, index) => {
    const word = { text: part, start, end: start + weights[index] * pace };
    start = word.end;
    return word;
  });
}

/** The lines with the time every word gets, and the rests in between. */
export function songLines(lines: LyricLine[], duration: number): SungLine[] {
  const timed = lines.map((line) => ({ time: line.time ?? 0, text: line.text.replaceAll('♪', '').trim() }));
  if (timed.length && timed[0].text) timed.unshift({ time: 0, text: '' });
  const kept = timed.filter(
    (line, index) => line.text || (timed[index + 1]?.time ?? duration) - line.time >= REST_SECONDS,
  );
  return kept.map(({ time, text }, index) => {
    const end = Math.max(time, kept[index + 1]?.time ?? duration);
    return { time, end, words: sing(text, time, end) };
  });
}
