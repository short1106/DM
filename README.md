# Dulidan Music

A self-hosted, private music player for you and a few friends. Search, albums and covers come from
Deezer's public catalogue, the audio from YouTube or SoundCloud through yt-dlp. It runs as a web
app with a REST API and installs as a PWA on phones.

- Works out of the box: no API key, no account, no cost.
- Tracks are matched by ISRC and name, scored, checked and remembered. A wrong match can be
  replaced with one tap.
- Audio is cached on disk with a size limit, and the next tracks in the queue are loaded ahead.
- Several people can share a server, each with their own playlists, queue and settings.

## Setup

1. Install [Docker](https://docs.docker.com/get-docker/) with Compose and clone this repository.
2. Start everything: `docker compose up -d --build`
3. Open <http://127.0.0.1:8080>. The API documentation is at `/api/docs`.

Database and cache live in the volumes `dulidan_data` and `dulidan_cache`. To change a setting, copy
`.env.example` to `.env`, edit it and run `docker compose up -d` again. Updates migrate an existing
database at startup; playlists, favorites and matches are kept.

### Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `METADATA_PROVIDER` | `deezer` | Catalogue: `deezer`, `itunes` or `spotify` |
| `METADATA_FALLBACK` | `itunes` | Catalogues to ask next, comma separated, may be empty |
| `AUDIO_CHAIN` | `youtube,soundcloud` | Audio sources in the order they are tried |
| `MAX_CONCURRENT_DOWNLOADS` | `3` | Simultaneous downloads of the whole server |
| `CACHE_MAX_GB` | `20` | Size limit of the audio cache |
| `PORT`, `BIND_ADDRESS` | `8080`, `127.0.0.1` | Where the web app listens |
| `AUTH_PROVIDER` | `local` | `local` or `supabase` |
| `INVITES_REQUIRED` | `true` | Whether new accounts need an invite |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWKS_URL` | | See the roadmap below |
| `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` | | Only for the Spotify adapter |
| `SPOTIFY_REDIRECT_URI` | `http://127.0.0.1:8080/api/auth/spotify/callback` | Target of the account link |

In local mode there is no login: whoever can open the page can use it. That is why it listens on
this machine only by default.

## Configuring sources

**Metadata.** Searches go to `METADATA_PROVIDER`. If it finds nothing or is down, the catalogues in
`METADATA_FALLBACK` are asked in order. Albums, artists and tracks are opened in the catalogue they
came from, which is part of their ID (`deezer:6575789`).

| | Login | ISRC | Playlist import | Requests |
| --- | --- | --- | --- | --- |
| `deezer` | none | yes | public playlists, by link | 10 per second |
| `itunes` | none | no | no | 2 per second |
| `spotify` | app credentials | yes | playlists of the linked account | set by Spotify |

Changing the provider needs no migration. Saved tracks keep working, but the same song found in
another catalogue is a new entry.

**Audio.** For every track the sources in `AUDIO_CHAIN` are tried until one delivers a file that
passes these checks:

- its length differs from the catalogue by at most five seconds,
- it has at least 96 kbit/s,
- the uploader is the artist or an official channel (known from the search result, so an unsuitable
  upload is not even downloaded).

If no source delivers, the track is marked as failed together with the last source and its reason,
and a version can be picked by hand in the player. Users can choose their own order under
"Einstellungen".

**Outages.** When a source fails three times in a row for reasons of its own, such as a block or a
server error, it is paused for ten minutes for everybody and the app says so in a banner. An
administrator can end the pause under "Verwaltung" → "Quellen".

### Spotify is optional

The app does not depend on Spotify: its Web API requires a registered app with credentials, limits
what personal apps may read, and can change those terms for existing apps. Deezer's catalogue covers
the same needs without a login, so nobody has to register anything to run this project.

The adapter is there for importing playlists from a Spotify account. To use it:

1. Create an app in the [Spotify dashboard](https://developer.spotify.com/dashboard) with the
   "Web API" option and the redirect URI `http://127.0.0.1:8080/api/auth/spotify/callback`.
2. Enter `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET` in `.env` and restart.
3. Link the account under "Einstellungen". Its playlists then appear in the import dialog.

`METADATA_PROVIDER=spotify` also moves search there. Spotify returns playlist contents only to the
owner and collaborators of a playlist, and search pages hold ten results.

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
4. As administrator, enter `cookies.txt` under "Einstellungen" → "Cookie-Datei".

The file is read again for every download, so replacing it takes effect immediately. It gives
access to that Google account: use a separate account and never commit the file (the folder is
ignored by git). A proxy can be set in the same place. Both apply to the whole server.

## Sharing the server

### Accounts and invites

With `AUTH_PROVIDER=supabase` everybody has an account, and new ones need an invite:

1. Sign in first yourself. The first account becomes the administrator and needs no invite, so do
   this before anybody else knows the address.
2. Open "Verwaltung" (the shield icon), create an invite and send the copied link.
3. The other person opens the link, signs in and confirms the code. Every code works once.

A signed-in person without an invite can do nothing but enter a code. Deleting a user removes their
playlists and settings; coming back takes a new invite. The page also shows statistics and the state
of the sources.

In local mode there is one user, who is the administrator. Invites can be created there but have no
effect.

### Limits with several users

| Per user and minute | |
| --- | --- |
| Searches | 30 |
| Started tracks | 20 |
| Changes to playlists and favorites, imports | 60 |

Beyond that the API answers `429` with a `Retry-After` header. Seeking inside a track is not
counted.

- **Downloads are shared.** Three run at once for the whole server. What somebody is waiting for
  goes first, and running prefetches make room for it. With three people starting uncached tracks at
  the same moment, a fourth waits.
- **The connection is shared.** To YouTube and SoundCloud all users look like one visitor. The more
  people listen to new music, the sooner YouTube asks for cookies, and the cookies of one account
  then serve everybody.
- **The cache is shared.** A recording is loaded once, whoever asks first. When the limit is
  reached, the files not played for the longest time are removed, however old they are.
- **One process.** Slots, request limits and pauses live in memory, so run a single backend
  container with a single worker. That is plenty for a circle of friends. A restart resets them.

### A second instance on Oracle Cloud Always Free

A small ARM machine from Oracle's
[Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
offer is enough, all images are available for ARM:

1. Create an instance with the shape `VM.Standard.A1.Flex` and Ubuntu, within the limits marked
   "Always Free-eligible". If the region has no capacity, try again later.
2. Connect with SSH, [install Docker](https://docs.docker.com/engine/install/ubuntu/), clone this
   repository and run `docker compose up -d --build`.
3. Install Tailscale as described below. No port has to be opened in Oracle's network, and
   `BIND_ADDRESS` stays at `127.0.0.1`.
4. Provide cookies for YouTube. Addresses of data centers are asked for a sign-in much more often
   than those at home.

The instances are independent: each has its own database, cache and invites. To move, stop the stack
and copy `dulidan.db` out of the volume `dulidan_data`; the cache fills itself again. Keep a backup
of that file, because Oracle can reclaim Always Free instances that are idle for a longer time.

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
stand-ins, Deezer and iTunes by recorded answers (`backend/tests/recorded`), yt-dlp and ffmpeg run
for real. After changing `backend/models.py`, create a migration:

```bash
.venv/bin/alembic -c backend/alembic.ini revision --autogenerate -m "describe the change"
```

Migrations run automatically at startup.

## Design decisions

- **Three neutral interfaces.** `MetadataProvider` (`backend/metadata`), `AudioSource`
  (`backend/audio`) and `AuthProvider` (`backend/auth`). A new catalogue or audio source is one
  class and one entry in a table.
- **Deezer only for metadata.** Deezer serves full tracks encrypted, so it is not an audio source
  here and the app stores no Deezer login.
- **The gate looks twice.** Uploader and stated length are checked before a download, real length
  and bitrate afterwards. A version chosen by hand is not checked.
- **Slots, not a queue per user.** Downloads belong to tracks. Several listeners share one download,
  and it counts as urgent as long as one of them is waiting for it. An evicted prefetch starts over.
- **Rate limits are dependencies,** not middleware, because they count per user and the user is only
  known after authentication.
- **Cache keys name the source** (`youtube:<id>`, `soundcloud:<id>`). YouTube directories keep their
  old names, so a cache from before stays valid.
- **Cookies and proxy belong to the administrator,** because they decide what the server connects to
  and downloads are shared.
- **Whole files, then ranges.** The first play of a track waits until it is downloaded and
  converted. Its size is known from then on, which is what correct `Content-Range` headers and
  seeking everywhere in the track need. Prefetching hides the wait for all following tracks.
- **Copy before transcoding.** YouTube offers Opus and AAC. The matching stream is requested and
  repackaged without loss (WebM, or fragmented MP4 with a segment index for Safari). ffmpeg only
  re-encodes when the wanted codec is missing.
- **ISRC as a preference.** YouTube does not expose ISRCs. A video found by searching for the ISRC
  is preferred, but only if it also reaches the regular score of 55.
- **Failed is not always final.** A track for which no source has a suitable version stays `failed`
  until one is chosen. If a source was down or blocked, the next play tries again.
- **The queue is the play order.** Shuffling rewrites it on the server, so prefetching always knows
  what comes next.
- **Additional endpoints and tables.** Beyond the specified API there are
  `GET /api/playlists/{id}`, `/api/favorites`, `GET /api/sources`, `GET /api/spotify/playlists` and
  `DELETE /api/auth/spotify`. Favorites are a regular playlist. `tracks.resolve_error` keeps the
  reason of a failure for the UI, because media elements cannot read error responses. Linked
  Spotify accounts are stored in `spotify_tokens`.
- **Spotify login returns a URL.** `GET /api/auth/spotify/login` answers with the address to open
  instead of redirecting, because a page navigation could not carry the user's bearer token.
- **Artist pages use search with Spotify.** It removed the top-tracks endpoint for personal apps, so the
  page shows the most relevant search results by exactly that artist.
- **Imports are copies.** Importing the same playlist twice creates two playlists, so an import
  never overwrites local changes.
- **Cookie files are confined** to the `cookies` folder, so the setting cannot reach other files.

## Roadmap: Supabase Auth

The backend is ready: `SupabaseProvider` verifies access tokens, invites control who gets an
account, and every query is filtered by `user_id`. The steps for the switch:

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
4. **Switch.** Set `AUTH_PROVIDER=supabase` and `SUPABASE_URL` in `.env` and restart. Then
   sign in yourself before sharing the address, the first account becomes the administrator. Projects
   on Supabase's free plan are paused after a period without activity and have to be resumed in the
   dashboard.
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
   UPDATE downloads SET user_id = '<uuid>' WHERE user_id = 'local';
   UPDATE invites SET created_by = '<uuid>' WHERE created_by = 'local';
   COMMIT;
   ```

   Keep the `local` row in `users`, it is recreated at startup and backs the column default.
6. **Row Level Security.** SQLite has none, so isolation rests on the `user_id` filters in the API.
   If the data moves to Supabase Postgres, enable RLS on every table with a `user_id` and use a
   policy such as `USING (user_id = auth.uid()::text)`. The API must then connect with the user's
   token, since the service role bypasses RLS. `tracks` stays readable for all signed-in users and
   writable for the API only.
