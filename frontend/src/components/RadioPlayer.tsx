import { Heart, LoaderCircle, Pause, Play, X } from 'lucide-react';
import { useSaveChannel, useSavedChannels } from '../lib/queries';
import type { Channel } from '../lib/types';
import { useLive } from '../player/live';
import { Cover } from './Cover';
import { VolumeControl } from './Player';

export function SaveButton({ channel }: { channel: Channel }) {
  const { data } = useSavedChannels();
  const save = useSaveChannel();
  const saved = data?.some((entry) => entry.kind === channel.kind && entry.id === channel.id) ?? false;
  return (
    <button
      type="button"
      className={`icon-btn ${saved ? '!text-accent' : ''}`}
      disabled={!data}
      onClick={() => save.mutate({ channel, saved: !saved })}
      aria-pressed={saved}
      aria-label={`${channel.name} merken`}
    >
      <Heart size={18} fill={saved ? 'currentColor' : 'none'} />
    </button>
  );
}

function PlayButton({ className }: { className: string }) {
  const playing = useLive((s) => s.playing);
  const loading = useLive((s) => s.loading);
  const Icon = loading ? LoaderCircle : playing ? Pause : Play;
  return (
    <button
      type="button"
      onClick={useLive.getState().toggle}
      aria-label={playing ? 'Pause' : 'Abspielen'}
      aria-busy={loading}
      className={`flex shrink-0 items-center justify-center rounded-full bg-accent text-ink transition duration-150 hover:bg-glow active:scale-90 ${className}`}
    >
      <Icon className={`h-1/2 w-1/2 ${loading ? 'animate-spin' : ''}`} fill={loading ? 'none' : 'currentColor'} aria-hidden />
    </button>
  );
}

function CloseButton() {
  return (
    <button type="button" className="icon-btn" onClick={useLive.getState().stop} aria-label="Radio schließen">
      <X size={20} />
    </button>
  );
}

function useStatus(channel: Channel): string {
  const error = useLive((s) => s.error);
  const loading = useLive((s) => s.loading);
  const playing = useLive((s) => s.playing);
  if (error) return error;
  if (loading) return 'Verbindung wird aufgebaut …';
  return playing ? channel.detail || 'Live' : 'Pausiert';
}

/** In place of the music player while a station is tuned in. */
export function RadioDock({ channel }: { channel: Channel }) {
  const status = useStatus(channel);
  return (
    <section aria-label="Radio" className="flex h-[76px] items-center gap-3 border-t border-line bg-ink pl-4 pr-2">
      <Cover url={channel.logo_url} className="h-14 w-14" />
      <div className="min-w-0 flex-1" role="status">
        <p className="truncate font-display text-lg font-bold leading-tight">{channel.name}</p>
        <p className="truncate text-sm text-mist">{status}</p>
      </div>
      <PlayButton className="h-12 w-12" />
      <CloseButton />
    </section>
  );
}

export function RadioPanel({ channel }: { channel: Channel }) {
  const status = useStatus(channel);
  return (
    <section
      aria-label="Radio"
      className="flex w-[clamp(300px,30vw,428px)] shrink-0 flex-col gap-6 overflow-y-auto bg-deep px-[clamp(20px,2vw,28px)] py-7"
    >
      <div className="flex items-start gap-2">
        <div className="min-h-16 min-w-0 flex-1" role="status">
          <p className="line-clamp-2 break-words font-display text-3xl font-extrabold leading-none tracking-tight">
            {channel.name}
          </p>
          <p className="mt-1.5 text-mist">{status}</p>
        </div>
        <SaveButton channel={channel} />
        <CloseButton />
      </div>
      <Cover url={channel.logo_url} className="aspect-square w-full max-w-[min(280px,38vh)] self-center !object-contain" />
      <PlayButton className="h-[72px] w-[72px] self-center" />
      <VolumeControl />
    </section>
  );
}
