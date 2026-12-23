import { Vinyl } from './Vinyl';

interface Props {
  /** Puts the needle down and lets the record turn. */
  playing: boolean;
  /** Turns the record by hand, a little for every step. */
  steps: number;
  className?: string;
}

/** The record of the login page. It follows the typing and starts while somebody is signed in. */
export function Turntable({ playing, steps, className = '' }: Props) {
  return (
    <div aria-hidden className={`turntable relative aspect-square shrink-0 ${className}`}>
      <div className="h-full w-full transition-transform duration-500 ease-out" style={{ rotate: `${steps * 9}deg` }}>
        <Vinyl url={null} turning={playing} className="h-full w-full" />
      </div>
      <svg viewBox="0 0 100 100" className="absolute inset-0 h-full w-full overflow-visible">
        <g className="tonearm" data-down={playing} strokeLinecap="round" strokeLinejoin="round" fill="none">
          <path d="M98 8L94 44L82 60" stroke="#0e0b14" strokeWidth="3.6" />
          <path d="M98 8L94 44L82 60" stroke="#d9d0e6" strokeWidth="1.7" />
          <path d="M84.5 56.7L80 62.7" stroke="#f6f3fa" strokeWidth="4" strokeLinecap="butt" />
          <circle cx="98" cy="8" r="5.5" fill="#1f192a" stroke="#b3a9c4" strokeWidth="1" />
          <circle cx="98" cy="8" r="2" fill="#d9d0e6" />
        </g>
      </svg>
    </div>
  );
}
