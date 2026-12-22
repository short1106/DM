# Dulidan Music

A self-hosted, private music player. Spotify provides the metadata (search, albums, covers,
playlists), the audio comes from YouTube through yt-dlp. It runs as a web app with a REST API and
installs as a PWA on phones.

- Listening needs no Spotify login. An account link is only used to import your own playlists.
- Tracks are matched to YouTube by ISRC and name, scored, and remembered. A wrong match can be
  replaced with one tap.
- Audio is cached on disk with a size limit, and the next tracks in the queue are loaded ahead.

## Setup

1. Install [Docker](https://docs.docker.com/get-docker/) with Compose and clone this repository.
2. Create an app in the [Spotify dashboard](https://developer.spotify.com/dashboard) with the
   "Web API" option and the redirect URI `http://127.0.0.1:8080/api/auth/spotify/callback`.
3. Copy the configuration: `cp .env.example .env`
4. Enter `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET` in `.env`.
5. Start everything: `docker compose up -d --build`
6. Open <http://127.0.0.1:8080>. The API documentation is at `/api/docs`.

Database and cache live in the volumes `dulidan_data` and `dulidan_cache`.

### Limits set by Spotify

These apply to personal apps in the Spotify dashboard and cannot be changed in this project:

- Spotify requires the **owner of the dashboard app** to have a Premium subscription. Listeners do
  not need one, and nothing is ever played through Spotify.
- Playlist contents are only returned to the owner and collaborators of a playlist. To import one,
  link your account under "Einstellungen" first. For somebody else's playlist, copy its tracks into
  a playlist of your own in Spotify and import that.
- Search pages hold ten results, so a search for 20 tracks takes two requests.

### Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` | | Credentials of the Spotify app |
| `SPOTIFY_REDIRECT_URI` | `http://127.0.0.1:8080/api/auth/spotify/callback` | Target of the account link |
| `CACHE_MAX_GB` | `10` | Size limit of the audio cache |
| `PORT`, `BIND_ADDRESS` | `8080`, `127.0.0.1` | Where the web app listens |
| `AUTH_PROVIDER` | `local` | `local` or `supabase` |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWKS_URL` | | See the roadmap below |

In local mode there is no login: whoever can open the page can use it. That is why it listens on
this machine only by default.

## When YouTube blocks downloads

The player then says that YouTube blocks the request. First update yt-dlp, which fixes most
problems:

```bash
docker compose build --no-cache backend && docker compose up -d
```

If that is not enough, provide cookies of a YouTube session:

1. Open a private browser window, sign in to YouTube and open `https://www.youtube.com/robots.txt`
   in the same tab.
2. Export the cookies of `youtube.com` in Netscape format, for example with the extension
   "Get cookies.txt LOCALLY", then close the window. YouTube rotates cookies of windows that stay
   open, which would invalidate the export.
3. Save the file as `cookies/cookies.txt` next to `docker-compose.yml` and make sure it is readable
   for the container (`chmod 644 cookies/cookies.txt`).
4. Enter `cookies.txt` under "Einstellungen" → "Cookie-Datei".

The file is read again for every download, so replacing it takes effect immediately. It gives
access to that Google account: use a separate account and never commit the file (the folder is
ignored by git). A proxy can be set in the same place.

## Access from anywhere with Tailscale

1. Install [Tailscale](https://tailscale.com/download) on the server and on your phone, and sign in
   with the same account.
2. Enable HTTPS certificates in the Tailscale admin console under "DNS".
3. Run this on the server:

   ```bash
   tailscale serve --bg 8080
   ```

4. Open the printed address, `https://<server>.<tailnet>.ts.net`, on your phone.

This stays inside your tailnet, no port is opened to the internet. HTTPS matters because browsers
only allow installation and offline support on secure origins. To link a Spotify account through
this address, set `SPOTIFY_REDIRECT_URI` to
`https://<server>.<tailnet>.ts.net/api/auth/spotify/callback`, add the same URI to the Spotify app
and restart.

## Install as an app

- **Android (Chrome):** open the HTTPS address, menu ⋮ → "App installieren".
- **iPhone and iPad (Safari):** open the HTTPS address, share button → "Zum Home-Bildschirm".

Playback can be controlled from the lock screen and with headset buttons.

## Development

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
```

```bash
.venv/bin/uvicorn backend.main:app --reload
```

```bash
cd frontend && npm install && npm run dev
```

ffmpeg must be installed. The backend reads `.env` from the repository root and creates `data/`
and `cache/` there. Run the tests with `.venv/bin/pytest`: Spotify and YouTube are replaced by local
stand-ins, yt-dlp and ffmpeg run for real. After changing `backend/models.py`, create a migration:

```bash
.venv/bin/alembic -c backend/alembic.ini revision --autogenerate -m "describe the change"
```

Migrations run automatically at startup.

## Design decisions

- **Whole files, then ranges.** The first play of a track waits until it is downloaded and
  converted. Its size is known from then on, which is what correct `Content-Range` headers and
  seeking everywhere in the track need. Prefetching hides the wait for all following tracks.
- **Copy before transcoding.** YouTube offers Opus and AAC. The matching stream is requested and
  repackaged without loss (WebM, or fragmented MP4 with a segment index for Safari). ffmpeg only
  re-encodes when the wanted codec is missing.
- **ISRC as a preference.** YouTube does not expose ISRCs. A video found by searching for the ISRC
  is preferred, but only if it also reaches the regular score of 55.
- **Failed is not final for downloads.** A track without a match stays `failed` until a version is
  chosen. If a match exists and only its download failed, the next play tries again.
- **The queue is the play order.** Shuffling rewrites it on the server, so prefetching always knows
  what comes next.
- **Additional endpoints and tables.** Beyond the specified API there are
  `GET /api/playlists/{id}`, `/api/favorites`, `GET /api/spotify/playlists` and
  `DELETE /api/auth/spotify`. Favorites are a regular playlist. `tracks.resolve_error` keeps the
  reason of a failure for the UI, because media elements cannot read error responses. Linked
  Spotify accounts are stored in `spotify_tokens`.
- **Spotify login returns a URL.** `GET /api/auth/spotify/login` answers with the address to open
  instead of redirecting, because a page navigation could not carry the user's bearer token.
- **Artist pages use search.** Spotify removed the top-tracks endpoint for personal apps, so the
  page shows the most relevant search results by exactly that artist.
- **Imports are copies.** Importing the same playlist twice creates two playlists, so an import
  never overwrites local changes.
- **Cookie files are confined** to the `cookies` folder, because the setting is per user while the
  file system is not.

## Roadmap: Supabase Auth

The backend is ready: `SupabaseProvider` verifies access tokens, creates users on first sight, and
every query is filtered by `user_id`. The steps for the switch:

1. **Signing keys (JWKS instead of a shared secret).** In the Supabase dashboard, move the project
   to asymmetric JWT signing keys (ES256 or RS256). The backend only fetches public keys from
   `SUPABASE_URL/auth/v1/.well-known/jwks.json`. Tokens signed with the legacy HS256 secret are
   rejected on purpose.
2. **Client login.** Install `@supabase/supabase-js`, create a client from the project URL and anon
   key, and replace the marked spot in `frontend/src/auth/AuthContext.tsx` with
   `supabase.auth.signInWithPassword()`. Store `session.access_token` in `localStorage` under
   `dulidan.auth.token`. The API client and stream URLs pick it up from there.
3. **Token refresh.** Access tokens expire after about an hour. Subscribe to
   `supabase.auth.onAuthStateChange` and write the new token on `TOKEN_REFRESHED`. The player builds
   the stream URL when a track starts, so also reload the current source at its position if a seek
   fails after a refresh.
4. **Switch.** Set `AUTH_PROVIDER=supabase` and `SUPABASE_URL` in `.env` and restart. Disable public
   sign-ups in Supabase unless everyone may join.
5. **Backfill `local`.** Sign in once so that your user row exists, stop the stack, back up
   `dulidan.db`, then move the existing data to your real ID (Supabase dashboard →
   Authentication → Users):

   ```sql
   BEGIN;
   DELETE FROM settings WHERE user_id = '<uuid>';
   DELETE FROM spotify_tokens WHERE user_id = '<uuid>';
   UPDATE playlists SET user_id = '<uuid>' WHERE user_id = 'local';
   UPDATE playlist_items SET user_id = '<uuid>' WHERE user_id = 'local';
   UPDATE queue SET user_id = '<uuid>' WHERE user_id = 'local';
   UPDATE settings SET user_id = '<uuid>' WHERE user_id = 'local';
   UPDATE spotify_tokens SET user_id = '<uuid>' WHERE user_id = 'local';
   COMMIT;
   ```

   Keep the `local` row in `users`, it is recreated at startup and backs the column default.
6. **Row Level Security.** SQLite has none, so isolation rests on the `user_id` filters in the API.
   If the data moves to Supabase Postgres, enable RLS on every table with a `user_id` and use a
   policy such as `USING (user_id = auth.uid()::text)`. The API must then connect with the user's
   token, since the service role bypasses RLS. `tracks` stays readable for all signed-in users and
   writable for the API only.

`proxy` and `cookies_path` are per-user settings that influence what the server connects to.
Before inviting people you do not trust, restrict them to an administrator.
