# Dulidan Music

A self-hosted, private music player for you and a few friends. Search, albums and covers come from
Deezer's public catalogue, the audio from YouTube or SoundCloud through yt-dlp. It runs as a web
app with a REST API and installs as a PWA on phones.

- Works out of the box: no API key, no cost. Everybody signs in with their Dulidan account.
- Tracks are matched by ISRC and name, scored, checked and remembered. A wrong match can be
  replaced with one tap.
- Audio is cached on disk with a size limit, and the next tracks in the queue are loaded ahead.
- The start page shows what you played last, kept per account on the server (the latest 50 titles).
- Several people can share a server, each with their own playlists, queue and settings.
- In a [jam](#jam-listening-together) they listen together, everybody on their own device.

## Running it at home

This is the recommended way. YouTube judges visitors by their address: a home connection looks like
any other viewer, while addresses of cloud providers are asked for a sign-in much more often.

1. Install Python 3.12 or newer, Node.js 20 or newer and ffmpeg. With Docker running, the
   [PO token service](#po-tokens) is started as well.
2. Clone this repository and run this in its folder:

   ```bash
   make start
   ```

The first start installs the dependencies and builds the web app, later starts take seconds. The
browser opens <http://localhost:8080>. Create your account there first: the first one becomes
the administrator. The address for your phone is printed too, see [On the go](#on-the-go-zugriff-unterwegs).

If the port is taken, choose another one with `make start PORT=9090`. If your Python has another
name, add `PYTHON=python3`. Data lives in `data/`, `cache/` and `cookies/`.

To check whether audio really arrives, open <http://localhost:8080/api/diagnostics/audio>, see
[Diagnosis](#diagnosis).

## Running it with Docker Compose

The alternative for a machine that stays on, see [Permanent operation](#permanent-operation-dauerbetrieb).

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
| `YOUTUBE_POT_URL` | `http://127.0.0.1:4416` | PO token service, set by Compose itself |
| `COOKIES_HEARTBEAT_HOURS` | `6` | Hours between visits that keep the YouTube sign-in alive, `0` = off |
| `NOVNC_PORT` | `6080` | Port of the sign-in window, on this machine only |
| `FIREFOX_PROFILE` | | Compose only: Firefox profile to mount as `/browser` |
| `MAX_CONCURRENT_DOWNLOADS` | `3` | Simultaneous downloads of the whole server |
| `CACHE_MAX_GB` | `20` | Size limit of the audio cache |
| `HOST`, `PORT` | `0.0.0.0`, `8080` | Where the app listens. `127.0.0.1` keeps it on this machine |
| `AUTH_PROVIDER` | `supabase` | `supabase` with accounts, `local` without any login |
| `INVITES_REQUIRED` | `false` | Whether new accounts need an invite |
| `ADMIN_EMAIL` | | Account that becomes the administrator, empty means the first one |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWKS_URL` | | Another Supabase project, empty means the [Dulidan account](#accounts) |
| `PUBLIC_DOMAIN`, `COMPOSE_PROFILES` | | See [your own address](#on-a-server-without-your-pc) |
| `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` | | Only for the Spotify adapter |
| `SPOTIFY_REDIRECT_URI` | `http://127.0.0.1:8080/api/auth/spotify/callback` | Target of the account link |

Whoever can open the page can create an account and listen. By default that is everyone in your
network, so that your phone can play. With `AUTH_PROVIDER=local` there is no login at all, and
everybody can also change the settings. Set `HOST=127.0.0.1` in
networks you do not trust and on machines with a public address, and never forward the port in your
router. An older `.env` with `BIND_ADDRESS` keeps working with Compose, `HOST` comes first.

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
- the uploader is the artist or an official channel. Without such an upload, one by somebody else is
  accepted if its title names artist and song, its length fits and it is no cover, remix or live
  version. This is known from the search result, so an unsuitable upload is not even downloaded.

If a version is gone, blocked or of poor quality, up to two more of the same source are tried.

**When nothing fits exactly.** If no source has such a version, a second, wider search takes the
closest recording of the same song: a music video with an intro, another cut, an upload by somebody
else or a live recording. Title and artist still have to match, covers, karaoke and remixes stay out,
and it needs 64 kbit/s. Recordings from the artist's own channel come first.

If no source delivers, the track is marked as failed together with the last source and its reason,
and a version can be picked by hand in the player. Users can choose their own order under
"Einstellungen".

When a queue reaches a track that is not available, the player skips it.

**Uploads.** Remixes, live recordings and unreleased songs are often in no catalogue. The search
offers to look for them among the uploads on YouTube and SoundCloud, and does so by itself if the
catalogue finds nothing. They work like any other track, in playlists too. A song that is on neither
of the two cannot be played.

**Outages.** When a source fails three times in a row for reasons of its own, such as a block or a
server error, it is paused for ten minutes for everybody and the app says so in a banner. An
administrator can end the pause under "Verwaltung" → "Quellen".

### Bringing favorites and playlists along from Spotify

"Playlists" → "Importieren" takes a file, so nobody needs a developer account. Either kind works:

- The ZIP with the "Kontodaten" from Spotify's [privacy page](https://www.spotify.com/account/privacy/),
  which arrives by e-mail after a few days. It has the liked songs and all playlists.
- CSV files of an export tool such as [Exportify](https://exportify.app), one by one or as a ZIP.
  Any CSV with a title and an artist column is accepted, so exports from other services work too.

People choose which lists to take. Each track is then looked up in the catalogue, by ISRC if the
file has one and by artist and title otherwise, about three per second. That happens on the server,
so the app can be closed meanwhile. Liked songs are added to "Lieblingssongs" without duplicates,
and every other list becomes a playlist.

No track is left out. What the catalogue does not have is stored with the details from the file and
listed at the end; playing it searches YouTube and SoundCloud like for any other track. Importing a
file again completes playlists of the same name instead of doubling them.

A file can have up to 25 MB and 20,000 tracks. Of Spotify's ZIP only the library and the playlists
are read, and no file is kept. A restart ends a running import; lists that were complete are saved.

### Spotify is optional

The app does not depend on Spotify: its Web API requires a registered app with credentials, limits
what personal apps may read, and can change those terms for existing apps. Deezer's catalogue covers
the same needs without a login, so nobody has to register anything to run this project.

The adapter is there for importing playlists directly from a linked Spotify account. To use it:

1. Create an app in the [Spotify dashboard](https://developer.spotify.com/dashboard) with the
   "Web API" option and the redirect URI `http://127.0.0.1:8080/api/auth/spotify/callback`.
2. Enter `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET` in `.env` and restart.
3. Link the account under "Einstellungen". Its playlists then appear in the import dialog.

`METADATA_PROVIDER=spotify` also moves search there. Spotify returns playlist contents only to the
owner and collaborators of a playlist, and search pages hold ten results.

## Keeping YouTube working

YouTube carries most of the playback. Four things keep it going, in this order of effect.

### 1. A current yt-dlp

YouTube changes often, and an update fixes most problems. Locally:

```bash
make update
```

With Compose this happens by itself once [automatic updates](#automatic-updates) are on.

### 2. Cookies

When YouTube answers "Sign in to confirm you're not a bot", it wants to see a signed-in account. The
app has its own Firefox profile for that and keeps the sign-in alive. Use a separate Google account:
the cookies give full access to it, and they serve everybody on this server.

**Sign in once, in three steps:**

1. Open "Verwaltung" → "YouTube-Anmeldung" → "Anmelden". Without Docker, `make cookies-login` does
   the same and installs the browser on the first run.
2. Sign in to YouTube in the Firefox window. On a machine without a screen, and always with Compose,
   the window appears in your browser at the address shown, which only works on the machine itself.
3. Wait until YouTube appears. The window closes by itself. "YouTube prüfen" loads a piece of audio
   to show that it works.

**What happens afterwards.**

- Every six hours Firefox visits YouTube in the background, which prolongs the session.
- If YouTube blocks a download, or if the cookies are gone, the app brings back the last good ones,
  visits YouTube right away and repeats the download once. There are never two visits within
  15 minutes, no matter how many downloads fail.
- Only if YouTube has ended the session does the banner "YouTube-Cookies abgelaufen" appear, with a
  button for a new sign-in. The [diagnosis](#diagnosis) then reports `cookies_expired`.
- "Verwaltung" shows the last visit, its result and the next one.

**Settings.** `COOKIES_HEARTBEAT_HOURS` in `.env` sets the interval in hours, at least a quarter of
an hour apart. `0` switches the visits off, also those after a block. The profile lies in
`data/browser-profile`, with Compose in the volume `dulidan_data`. Another folder can be entered
under "Einstellungen" → "Browser-Profil" as `firefox:/path/to/folder`; it has to exist and be empty at first.
Without the browser (`make browser` installs it) the app runs normally and uses the cookie file.

**A server without a screen.** Either forward the window to your PC with
`ssh -L 6080:localhost:6080 name@server`, press "Anmelden" and open the address on the PC. Or sign in
on the PC and copy the profile. With Compose on both sides:

1. On the PC, pack the profile and copy it to the folder of the app on the server:

   ```bash
   docker compose exec backend tar -czf /tmp/browser-profile.tgz -C /data browser-profile
   ```

   ```bash
   docker compose cp backend:/tmp/browser-profile.tgz browser-profile.tgz
   ```

   ```bash
   scp browser-profile.tgz name@server:dulidan-music/
   ```

2. On the server, unpack it:

   ```bash
   docker compose cp browser-profile.tgz backend:/tmp/browser-profile.tgz
   ```

   ```bash
   docker compose exec -u root backend chmod 644 /tmp/browser-profile.tgz
   ```

   ```bash
   docker compose exec backend tar -xzf /tmp/browser-profile.tgz -C /data
   ```

3. Delete `browser-profile.tgz` on both machines, because it contains the sign-in, and run
   `docker compose exec -u root backend rm /tmp/browser-profile.tgz` on both. From then on use the
   profile on the server only: two copies of one session would invalidate each other.

Without Docker, stop the app and copy the folder `data/browser-profile`.

**From your own browser.** yt-dlp can also read a profile you maintain yourself: enter
`firefox:/path/to/profile`, its "Root Directory" in `about:profiles`. With Compose, set
`FIREFOX_PROFILE=/path/to/profile` in `.env` and enter `firefox:/browser`. The app only reads such a
profile and never opens a browser on it, so it is not kept alive.

**From a file (fallback).** Used without a signed-in profile, and for the repeated request after a
block if the visit to YouTube did not help.

1. Open a private browser window, sign in to YouTube and open `https://www.youtube.com/robots.txt`
   in the same tab.
2. Export the cookies of `youtube.com` in Netscape format, for example with the extension
   "Get cookies.txt LOCALLY", then close the window. YouTube rotates cookies of windows that stay
   open, which would invalidate the export.
3. Save the file as `cookies/cookies.txt` in this repository. For Compose, make sure it is readable
   for the container (`chmod 644 cookies/cookies.txt`).
4. Enter `cookies.txt` under "Einstellungen" → "Cookie-Datei".

The file is read again for every download, so replacing it takes effect immediately. The folder is
ignored by git, never commit the file.

### 3. PO tokens

For some streams YouTube wants a proof-of-origin token, which only its own scripts can create. The
yt-dlp plugin
[bgutil-ytdlp-pot-provider](https://github.com/Brainicism/bgutil-ytdlp-pot-provider) is installed with
the backend and gets them from a small service. Nothing has to be configured:

- Compose runs the service as `pot`, reachable for the backend only.
- `make start` and `make dev` start it as the container `dulidan-pot` if Docker is running. Without
  Docker it is left out, and downloads work as long as YouTube does not insist on a token. To stop
  it: `docker rm -f dulidan-pot`.
- A service that does not answer is skipped and tried again after a minute.
- A service somewhere else is set with `YOUTUBE_POT_URL`. It has no login, so never expose it to the
  internet.

Plugin and service must have the same version. It is written in `backend/requirements.txt`,
`docker-compose.yml` and `Makefile`. If the service answers but fails, it is skipped for ten minutes,
because every attempt would delay the download by several seconds.

### 4. Player clients

yt-dlp can present itself as different YouTube players. The app uses the equivalent of
`--extractor-args "youtube:player_client=default,web_safari"`: the clients yt-dlp currently
recommends plus Safari's, which often still works when others are blocked. To try the same request on
the command line:

```bash
.venv/bin/yt-dlp -v --simulate --cookies-from-browser "firefox:/path/to/profile" --extractor-args "youtube:player_client=default,web_safari" "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
```

As a last resort, "Einstellungen" has a field for a proxy.

### Diagnosis

`GET /api/diagnostics/audio` (administrators) loads the first 256 KB of a fixed reference track from
every source, right now and from the real service. It takes up to a few minutes and answers per stage:

| Field | Meaning |
| --- | --- |
| `status` | `ok` only if the bytes arrived, otherwise `failed` |
| `reason` | Plain explanation in German |
| `problem` | `cookies_missing` or `cookies_expired` when YouTube asked for a sign-in |
| `error` | The unchanged message of yt-dlp |
| `http_status`, `duration_ms`, `bytes_loaded` | Last answer of the source, time and amount |

`po_token_service` is the version of the token service, or `null` if it cannot be reached, and
`po_token_error` says why it created no token.

## Permanent operation (Dauerbetrieb)

With a small computer at home that stays on, your PC can be off and the music still plays on your
phone. A Raspberry Pi 4 or 5 with a 64-bit system, or a NAS that runs Docker, is enough. The images
build for `arm64` and `amd64`, Compose picks the right one.

### With Docker Compose

1. On the device, install [Docker](https://docs.docker.com/engine/install/), clone this repository
   and start it:

   ```bash
   docker compose up -d --build
   ```

2. Let Docker start at boot. A NAS does that by itself, on Linux run:

   ```bash
   sudo systemctl enable docker
   ```

   All services have `restart: unless-stopped` and come back after a reboot or crash. Health checks
   are built in, `docker compose ps` shows their state.
3. Set up [Tailscale](#on-the-go-zugriff-unterwegs) on the device and your phone.
4. Sign in to YouTube once, see [Cookies](#2-cookies).
5. Turn on [automatic updates](#automatic-updates).

### On a server, without your PC

For a fresh Debian, Ubuntu or Raspberry Pi OS (64-bit) with at least 2 GB of memory, at home or
rented. One command installs Docker, the app, automatic updates and
[Tailscale](#from-anywhere-with-tailscale), for your own devices only:

```bash
curl -fsSL https://raw.githubusercontent.com/short1106/dm/HEAD/scripts/server.sh | sh
```

It asks you to sign in to Tailscale and prints the HTTPS address at the end. Open it on your phone or
PC and [install the app](#install-as-an-app). The app listens on the server itself only, nothing is
open to the internet. Then sign in to YouTube as described under [Cookies](#2-cookies).

To open it to everybody, use this command instead:

```bash
curl -fsSL https://raw.githubusercontent.com/short1106/dm/HEAD/scripts/server.sh | sh -s -- --public
```

- It asks for the e-mail of your existing Dulidan account. Only that one becomes the administrator,
  so no stranger can be faster (`ADMIN_EMAIL`).
- It asks whether everybody may create an account or only people with an invite (`INVITES_REQUIRED`).
- [Tailscale Funnel](https://tailscale.com/docs/features/tailscale-funnel) publishes the app at
  `https://<server>.<tailnet>.ts.net`. Visitors need neither Tailscale nor an invitation to it. Its
  bandwidth is limited, a larger audience needs a domain and a reverse proxy.
- Both answers are kept in `.env`, running the command again does not ask twice.

**With your own address.** Funnel's bandwidth is meant for a few listeners. For more, or without
Tailscale, use an address of your own. One from [DuckDNS](https://www.duckdns.org) is free, and so is
a server from [Oracle](#a-second-instance-on-oracle-cloud-always-free). The server needs a public
address and open ports 80 and 443:

```bash
curl -fsSL https://raw.githubusercontent.com/short1106/dm/HEAD/scripts/server.sh | sh -s -- --domain
```

It asks for the address, once for the DuckDNS token, which it does not store, and then the same
questions as above. Caddy gets the certificate and renews it. The backend refuses to run under a
public address without accounts.

Whoever opens the app to the public is responsible for the rights to the music it plays.

A device at home is the better choice: YouTube blocks addresses of data centers much more often.

### Automatic updates

Every 15 minutes a script on the host looks for a new version of the app and of yt-dlp, builds it and
restarts the app. Playback pauses for a few seconds then. If the new version does not start, the
previous one comes back together with the database from before, and that version is skipped. Installed
apps on phones and PCs update themselves the next time nothing is playing, so nothing ever has to be
installed again.

On Linux with systemd (`server.sh` already does this):

```bash
scripts/update.sh --install
```

On Windows with Docker Desktop, in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\update.ps1 -Install
```

To update right now, leave out the option. The updates come from the branch you cloned; local commits
are never overwritten. To switch them off, run `sudo systemctl disable --now dulidan-music-update.timer`
or `Unregister-ScheduledTask "Dulidan Music Update"`.

On Windows, also turn on "Start Docker Desktop when you sign in" in the settings of Docker Desktop.

### With systemd, without Docker

For Linux machines on which `make start` works. This installs `deploy/dulidan-music.service`, which
runs the app under your user, starts it at boot and restarts it after a crash:

```bash
make service
```

Status and log:

```bash
systemctl status dulidan-music
```

```bash
journalctl -u dulidan-music -f
```

Settings come from `.env` in this folder. After changing them, after `git pull` and after
`make update`, run `make service` again. The PO token service is started too if Docker is there and
your user may use it, otherwise it is skipped. Use either Compose or systemd, both want port 8080.

### Good to know

- **Storage.** The cache writes a lot. On a Raspberry Pi, use an SSD instead of the SD card, or lower
  `CACHE_MAX_GB`.
- **Load.** Most tracks are only repackaged. If a Raspberry Pi struggles, set
  `MAX_CONCURRENT_DOWNLOADS=1`.
- **Backup.** Everything that matters is `dulidan.db`, without Docker in `data/`, with Compose in the
  volume `dulidan_data`:

  ```bash
  docker compose exec -T backend python -c "import sqlite3; sqlite3.connect('/data/dulidan.db').execute(\"VACUUM INTO '/tmp/backup.db'\")" && docker compose cp backend:/tmp/backup.db ./dulidan-backup.db && docker compose exec -T backend rm /tmp/backup.db
  ```

## Sharing the server

### Accounts

Everybody signs in with a Dulidan account, the same one as in Dulidan Web and the other apps. New
ones are created at `/registrieren`.

- **Create yours first.** The first account on a server becomes its administrator and takes over
  the playlists, favorites and settings from the time without accounts. Do this before anybody else
  knows the address, or name the account in `ADMIN_EMAIL`.
- **Everybody has their own** playlists, queue and settings.
- **Passwords cannot be reset.** Other Dulidan apps encrypt their data with the password, so a reset
  would make that data unreadable.
- **Invites are optional.** With `INVITES_REQUIRED=true` a new account can do nothing until it has
  used a code. Create one under "Verwaltung" (the shield icon) and send the copied link. Every code
  works once.
- **Deleting a user** removes their data from this server, not the Dulidan account. Without invites
  they can come back and start empty.

Signing in needs the internet and the Supabase project. Projects on the free plan are paused after a
period without activity and have to be resumed in the dashboard.

### Jam: listening together

Start a jam under "Jam" and share the link or the code. Everybody with an account on the server can
join. All devices play the same track at the same position, and the queue belongs to everybody. The
person who started the jam can keep pausing, skipping and sorting to themselves; adding tracks is
always possible. When they end the jam, everybody gets their own queue back.

Jams live in the memory of the server and end when it restarts, or after half an hour without anybody.

### Radio

"Radio" has live stations from all over the world, by country and by name. There is nothing to set
up, and stations can be kept under "Deine Sender". They come from
[Radio Browser](https://www.radio-browser.info), a directory that its community maintains, and play in
place of the music player, on the lock screen too.

The server only reads the directory, the devices connect to the broadcasters themselves. If the app
is opened with https, stations that only offer plain http are left out, because browsers refuse them.
Radio is not available during a jam.

### Lyrics

The microphone in the player shows the lyrics. They come from [LRCLIB](https://lrclib.net), an open
database that needs no account; the server sends it title, artist and length. If an entry has times,
the current line fills with light word by word (LRCLIB times only lines, so the pace within a line is
an estimate), and a tap on a line jumps there. If the recording that plays has
another length, the text is shown without times.

### Limits with several users

| Per user and minute | |
| --- | --- |
| Searches | 30 |
| Started tracks | 20 |
| Changes to playlists and favorites, imports | 60 |
| Requests to the radio directory | 60 |
| Lyrics | 60 |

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
2. Connect with SSH and run a command from [On a server](#on-a-server-without-your-pc). Only
   `--domain` needs open ports: add two ingress rules to the security list of the network, source
   `0.0.0.0/0`, TCP, destination ports `80` and `443`.
3. Sign in to [YouTube](#2-cookies). Addresses of data centers are asked for a sign-in much more often
   than those at home.

The instances are independent: each has its own database, cache and invites. To move, stop the stack
and copy `dulidan.db` out of the volume `dulidan_data`; the cache fills itself again. Keep a backup
of that file, because Oracle can reclaim Always Free instances that are idle for a longer time.

## On the go (Zugriff unterwegs)

### In the same Wi-Fi

Open `http://<address of the server>:8080` on your phone, for example `http://192.168.178.20:8080`.
`make start` prints the address. Otherwise look it up:

- Linux: `hostname -I`
- macOS: `ipconfig getifaddr en0`
- Windows: `ipconfig`

If the page does not load, the firewall of the server blocks the port. Allow incoming connections for
Python or Docker when macOS or Windows asks. With `ufw`, run `sudo ufw allow from 192.168.0.0/16 to any port 8080 proto tcp`.
Guest networks often separate devices from each other. Give the server a fixed address in the router
so that it stays the same.

Search and playback work this way. Installing the app does not, because that needs HTTPS.

### From anywhere, with Tailscale

Tailscale connects your own devices privately, wherever they are. No port is opened to the internet.
It also provides the HTTPS address that phones require: browsers only offer installation and offline
support on a secure origin, and on iOS the installed app with controls on the lock screen
should run on one too.

1. Install [Tailscale](https://tailscale.com/download) on the server and on your phone, and sign in
   with the same account.
2. Enable MagicDNS and HTTPS certificates in the Tailscale admin console under "DNS".
3. Run this on the server. The setting survives a reboot:

   ```bash
   tailscale serve --bg 8080
   ```

4. Turn Tailscale on on your phone and open the printed address, `https://<server>.<tailnet>.ts.net`.

Use `tailscale serve` and not `tailscale funnel`, which publishes the app on the internet. If you want
that, set `ADMIN_EMAIL` first or use [`server.sh --public`](#on-a-server-without-your-pc). To link
a Spotify account through this address, set `SPOTIFY_REDIRECT_URI` to
`https://<server>.<tailnet>.ts.net/api/auth/spotify/callback`, add the same URI to the Spotify app
and restart.

### Install as an app

"Einstellungen" has a button for it, or the steps where the browser does not allow one:

- **Android (Chrome):** open the HTTPS address, menu ⋮ → "App installieren".
- **PC and Mac (Chrome, Edge):** open the HTTPS address, or <http://localhost:8080> on the server
  itself, and click the install icon in the address bar. The app gets its own window and icon.
- **iPhone and iPad (Safari):** open the HTTPS address, share button → "Zum Home-Bildschirm".

The lock screen shows title and cover. Its buttons and those of a headset control playback. Phones
allow sound only after a touch, so the first track starts when you tap it. The next tracks are loaded
ahead, which keeps the music going while the screen is off, and if the connection breaks, for example
when leaving the Wi-Fi, playback continues at the same position.

## Development

`make dev` runs the web app on <http://localhost:5280> with Vite and reloads it on every change. The
API listens on port 8280. Change the ports with `DEV_PORT` and `API_PORT`. Both listen on `HOST`, so
phones can test it as well. Vite accepts IP addresses and names ending in `.ts.net` and `.local`.

For a reloading backend, run the two parts yourself after `make setup`:

```bash
.venv/bin/uvicorn backend.main:app --reload
```

```bash
cd frontend && npm run dev
```

The backend reads `.env` from the repository root and creates `data/` and `cache/` there. Run the
tests with `make test`: Spotify and YouTube are replaced by local stand-ins, Deezer and iTunes by
recorded answers (`backend/tests/recorded`), yt-dlp and ffmpeg run for real. Whether the live
services deliver is a question for the [diagnosis](#diagnosis). After changing `backend/models.py`,
create a migration:

```bash
.venv/bin/alembic -c backend/alembic.ini revision --autogenerate -m "describe the change"
```

Migrations run automatically at startup.

## Design decisions

- **No CORS headers.** The web app always reaches the API at its own address, through Vite, nginx or
  the backend itself, so every address works without a list of allowed origins. Opening the API to
  other origins would let any website use a server without login.
- **Three neutral interfaces.** `MetadataProvider` (`backend/metadata`), `AudioSource`
  (`backend/audio`) and `AuthProvider` (`backend/auth`). A new catalogue or audio source is one
  class and one entry in a table.
- **Deezer for metadata only.** Deezer serves full tracks encrypted, so the audio comes from elsewhere
  and the app stores no Deezer login.
- **No previews.** A track plays in full or not at all. Excerpts are recognized by their length.
- **The gate looks twice.** Uploader and stated length are checked before a download, real length
  and bitrate afterwards. A version chosen by hand is not checked.
- **Slots, not a queue per user.** Downloads belong to tracks. Several listeners share one download,
  and it counts as urgent as long as one of them is waiting for it. An evicted prefetch starts over.
- **The server owns the clock of a jam.** Devices wait for changes with a long poll, compute the
  position themselves and jump if they are off by more than 0.8 seconds. The clock starts when the
  first device has loaded a track.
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
- **Imports by link are copies.** Importing the same playlist twice creates two playlists, so an import
  never overwrites local changes.
- **Cookie files are confined** to the `cookies` folder, so the setting cannot reach other files. A
  browser profile can be anywhere, which is another reason why only administrators can set it.

## How the Dulidan account works

All Dulidan apps share one Supabase project and one protocol. It is defined in `supabase/KONTO.md` of
[Dulidan Web](https://github.com/short1106/dasdfasfasf), `frontend/src/auth/session.ts` follows it.

- **The password stays on the device.** Supabase gets a value derived from it with PBKDF2. Rounds and
  salt must never change, otherwise nobody can sign in anymore.
- **No vault keys.** Dulidan Music keeps its data on your own server and does not use the encrypted
  vault, so it neither derives nor stores those keys. The app name `music` is reserved for it.
- **The server checks every token** with the public signing keys of the project (ES256 or RS256) from
  `SUPABASE_URL/auth/v1/.well-known/jwks.json`. It rejects tokens signed with the legacy HS256 secret,
  so the project has to use asymmetric JWT signing keys.
- **The app renews its token** before it expires. Signing out ends the session on that device only.
- **Plain http works.** Browsers hide WebCrypto there, so the derivation falls back to JavaScript.
- **Isolation rests on the `user_id` filters of the API,** because SQLite has no row level security.
