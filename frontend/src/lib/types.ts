export interface Track {
  id: number;
  spotify_id: string | null;
  isrc: string | null;
  title: string;
  artist: string;
  album: string;
  duration_ms: number;
  cover_url: string | null;
  youtube_id: string | null;
  resolve_score: number | null;
  resolve_state: 'pending' | 'ok' | 'failed' | 'manual';
  resolve_error: string | null;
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

export interface SpotifyPlaylist {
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
  playlists: SpotifyPlaylist[];
}

export interface Playlist {
  id: number;
  name: string;
  description: string;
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
  cookies_path: string;
  proxy: string;
  prefetch_count: number;
  audio_format: 'auto' | 'opus' | 'aac';
}

export interface Me {
  id: string;
  email: string | null;
  display_name: string | null;
  auth_provider: 'local' | 'supabase';
  spotify_connected: boolean;
}

export interface Favorites {
  playlist_id: number | null;
  track_ids: number[];
}
