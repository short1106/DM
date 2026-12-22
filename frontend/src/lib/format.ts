export function formatTime(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '0:00';
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = String(total % 60).padStart(2, '0');
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${rest}` : `${minutes}:${rest}`;
}

export function formatBytes(bytes: number): string {
  const megabytes = bytes / 1024 ** 2;
  const [value, unit] = megabytes < 1024 ? [megabytes, 'MB'] : [megabytes / 1024, 'GB'];
  return `${value.toLocaleString('de-DE', { maximumFractionDigits: 1 })} ${unit}`;
}

/** The server sends UTC without a zone marker. */
export function formatDate(timestamp: string): string {
  return new Date(`${timestamp}Z`).toLocaleDateString('de-DE', { dateStyle: 'medium' });
}

/** Takes a timestamp with a zone. */
export function formatMoment(timestamp: string): string {
  return new Date(timestamp).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
}

export function countTracks(count: number): string {
  return count === 1 ? '1 Titel' : `${count} Titel`;
}

export function totalLength(tracks: { duration_ms: number }[]): string {
  const minutes = Math.round(tracks.reduce((sum, t) => sum + t.duration_ms, 0) / 60000);
  return minutes < 60 ? `${minutes} Min.` : `${Math.floor(minutes / 60)} Std. ${minutes % 60} Min.`;
}
