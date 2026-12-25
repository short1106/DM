export interface Track {
  id: number;
  source: string;
  source_id: string | null;
  spotify_id: string | null;
  isrc: string | null;
  title: string;
  artist: string;
  album: string;
  duration_ms: number;
  cover_url: string | null;
  youtube_id: string | null;
  audio_source: string | null;
  audio_source_id: string | null;
  resolve_score: number | null;
  resolve_state: 'pending' | 'ok' | 'failed' | 'manual';
  resolve_error: string | null;
  resolve_error_source: string | null;
}

export interface LyricLine {
  text: string;
  /** Seconds from the start, null if the lyrics have no times. */
  time: number | null;
}

export interface Lyrics {
  synced: boolean;
  instrumental: boolean;
  lines: LyricLine[];
}

export interface Album {
  id: string;
  name: string;
  artist: string;
  artist_id: string | null;
  cover_url: string | null;
  release_date: string;
  total_tracks: number;
}

export interface Artist {
  id: string;
  name: string;
  image_url: string | null;
}

export interface AlbumDetail extends Album {
  tracks: Track[];
}

export interface ArtistDetail extends Artist {
  tracks: Track[];
  albums: Album[];
}

export interface RemotePlaylist {
  id: string;
  name: string;
  owner: string;
  cover_url: string | null;
  total_tracks: number | null;
}

export type SearchType = 'track' | 'album' | 'artist' | 'playlist';

export interface SearchResult {
  type: SearchType;
  tracks: Track[];
  albums: Album[];
  artists: Artist[];
  playlists: RemotePlaylist[];
}

export interface Playlist {
  id: number;
  name: string;
  description: string;
  source: string | null;
  source_id: string | null;
  spotify_id: string | null;
  cover_url: string | null;
  created_at: string;
  updated_at: string;
  track_count: number;
}

export interface ListItem {
  id: number;
  position: number;
  track: Track;
}

export interface PlaylistDetail extends Playlist {
  items: ListItem[];
}

export interface Candidate {
  youtube_id: string;
  title: string;
  channel: string;
  duration_ms: number | null;
  thumbnail_url: string;
  score: number | null;
  isrc_match: boolean;
  selected: boolean;
}

export interface Settings {
  cookies_browser: string;
  cookies_path: string;
  proxy: string;
  prefetch_count: number;
  audio_format: 'auto' | 'opus' | 'aac';
  audio_chain: string;
}

/** How to sign in, `url` and `key` belong to the Supabase project. */
export interface AuthConfig {
  provider: 'local' | 'supabase';
  url: string;
  key: string;
}

export interface Me {
  id: string;
  email: string | null;
  display_name: string | null;
  role: 'user' | 'admin';
  auth_provider: 'local' | 'supabase';
  invites_required: boolean;
  spotify_available: boolean;
  spotify_connected: boolean;
}

export interface Favorites {
  playlist_id: number | null;
  track_ids: number[];
}

export interface LibraryImport {
  state: 'ready' | 'running' | 'done' | 'failed';
  lists: { name: string; is_favorites: boolean; count: number }[];
  total: number;
  done: number;
  uncatalogued: string[];
  playlists: number;
  favorites: number;
  error: string | null;
}

export interface Station {
  id: string;
  name: string;
  /** ISO 3166-1, empty if unknown. */
  country: string;
  logo_url: string | null;
  /** The best stream first, the others are for when it fails. */
  streams: string[];
  hls: boolean;
  detail: string;
}

export interface StationPage {
  stations: Station[];
  next_offset: number | null;
}

export interface Source {
  name: string;
  label: string;
  status: 'ok' | 'degraded';
  last_error: string | null;
  retry_in: number;
  /** Waits for the administrator instead of for time to pass. */
  problem: 'cookies_missing' | 'cookies_expired' | null;
}

export interface Invite {
  code: string;
  created_by: string;
  used_by: string | null;
  created_at: string;
  used_at: string | null;
}

export interface Account {
  id: string;
  email: string | null;
  display_name: string | null;
  role: 'user' | 'admin';
  created_at: string;
}

export interface Heartbeat {
  mode: 'off' | 'no_browser' | 'no_profile' | 'on';
  result: 'ok' | 'signed_out' | 'failed' | null;
  reason: string | null;
  last_run: string | null;
  next_run: string | null;
}

export interface CookieLogin {
  state: 'open' | 'done' | 'cancelled' | 'failed';
  reason: string | null;
  /** Null when Firefox has opened on the screen of the server. */
  url: string | null;
}

export interface CookieCheck {
  ok: boolean;
  reason: string | null;
}

export interface Stats {
  users: number;
  cache_bytes: number;
  cache_max_bytes: number;
  cache_files: number;
  downloads_total: number;
  downloads_today: number;
  downloads_active: number;
  download_slots: number;
  sources: Source[];
  heartbeat: Heartbeat | null;
}

export interface JamEntry {
  id: number;
  track: Track;
  added_by: string | null;
  mine: boolean;
}

export interface Jam {
  code: string;
  version: number;
  is_host: boolean;
  can_control: boolean;
  guests_control: boolean;
  members: { name: string; is_host: boolean; is_me: boolean }[];
  entries: JamEntry[];
  index: number;
  playing: boolean;
  /** False while the first device is still loading, the position stands still until then. */
  started: boolean;
  position: number;
}

export interface JamInvitation {
  code: string;
  host: string;
  member_count: number;
}
