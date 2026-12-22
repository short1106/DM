import { usePlayer } from '../player/store';
import { Cover } from './Cover';
import { Mark } from './Logo';

/** The cover on a record with the logo as its label. It turns while music plays. */
export function Vinyl({ url, className = '' }: { url: string | null | undefined; className?: string }) {
  const turning = usePlayer((s) => s.playing && !s.loading);
  return (
    <div aria-hidden className={`relative aspect-square shrink-0 overflow-hidden rounded-full ${className}`}>
      <div className="vinyl absolute inset-0 rounded-full" data-paused={!turning}>
        <div className="absolute inset-[11%]">
          <Cover url={url} round placeholder="none" className="h-full w-full" />
        </div>
        <div className="absolute inset-[34%] flex items-center justify-center rounded-full bg-ink">
          <Mark className="ml-[6%] w-[46%]" />
        </div>
      </div>
      <div className="vinyl-shine absolute inset-0 rounded-full" />
    </div>
  );
}
