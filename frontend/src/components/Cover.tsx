import { Music2, User } from 'lucide-react';
import { useState } from 'react';

interface Props {
  url: string | null | undefined;
  className?: string;
  round?: boolean;
  /** What stands in for missing artwork. */
  placeholder?: 'icon' | 'none';
}

/** Decorative artwork, the title is always next to it as text. */
export function Cover({ url, className = '', round = false, placeholder = 'icon' }: Props) {
  const [broken, setBroken] = useState<string | null>(null);
  const shape = `shrink-0 overflow-hidden bg-raised ${round ? 'rounded-full' : 'rounded-md'} ${className}`;
  if (!url || url === broken) {
    const Icon = round ? User : Music2;
    return (
      <div className={`flex items-center justify-center text-mist ${shape}`}>
        {placeholder === 'icon' && <Icon className="h-2/5 w-2/5" aria-hidden />}
      </div>
    );
  }
  return <img src={url} alt="" loading="lazy" onError={() => setBroken(url)} className={`object-cover ${shape}`} />;
}

/** A sleeve inside a `group`: pointing at it lets the record look out. */
export function PlaylistCover({ url }: { url: string | null | undefined }) {
  return (
    <span className="relative block">
      <span aria-hidden className="sleeve-record vinyl-grooves absolute inset-[3%] rounded-full" />
      <Cover url={url} className="relative aspect-square w-full" />
    </span>
  );
}
