/** The logo is a play sign and a D at once. The facets are drawn in this order. */
const FACETS = [
  'M145 35.2C264.2 92.2 394 178.4 486 247Q500 257 500 260L492 266H356L348 260C296 220 220 178 145 156Z',
  'M127 492.3L145 484.8C264.2 427.8 394 341.6 486 273Q500 263 500 260H348C296 300 215 345 128 368Z',
  'M0 0H62C78.6 6 95.6 12.9 113 20.5V190L0 262Z',
  'M0 520H62C78.6 514 95.6 507.1 113 499.5L130 492V216L0 299Z',
];
/** The same facets as two pause bars. */
const PAUSE_FACETS = [
  'M290 40H440V268H290Z',
  'M290 260H440V480H290Z',
  'M60 40H210V199L60 287Z',
  'M210 236V480H60V324Z',
];
const COLORS = ['#d02cff', '#9a2be0', '#7a2cc4', '#9130d6'];

interface MarkProps {
  className?: string;
  /** Shows the pause bars instead of the play sign. */
  bars?: boolean;
  /** One colour, taken from the text around it. */
  plain?: boolean;
}

export function Mark({ className = '', bars = false, plain = false }: MarkProps) {
  return (
    <svg viewBox="0 0 500 520" aria-hidden className={`block shrink-0 ${className}`}>
      {(bars ? PAUSE_FACETS : FACETS).map((path, index) => (
        <path key={path} d={path} fill={plain ? 'currentColor' : COLORS[index]} />
      ))}
    </svg>
  );
}

/** Mark and name side by side, sized by the font size. */
export function Logo({ className = '' }: { className?: string }) {
  return (
    <span role="img" aria-label="Dulidan Music" className={`flex items-center gap-[0.65em] leading-none ${className}`}>
      <Mark className="w-[1.8em]" />
      <span className="flex flex-col gap-[0.26em] font-brand" aria-hidden>
        <span className="font-extrabold tracking-[0.04em]">DULIDAN</span>
        <span className="text-[0.6em] font-semibold tracking-[0.42em] text-mist">MUSIC</span>
      </span>
    </span>
  );
}
