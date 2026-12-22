#!/bin/sh
# Brings a Docker installation up to date: the app itself and yt-dlp. If the new version does not
# start, the previous one comes back.
#
#   scripts/update.sh            update now
#   scripts/update.sh --install  update every six hours (Linux with systemd)
set -eu
cd "$(dirname "$0")/.."

say() { echo "$(date '+%F %T') $*"; }

read_version() { sed -n 's/^YTDLP_VERSION=\([0-9.]*\).*/\1/p' .env 2>/dev/null | tail -n 1; }

write_version() {
    touch .env
    # Written through the existing file, which keeps its owner and mode.
    lines=$(grep -v '^YTDLP_VERSION=' .env || true)
    printf '%s\nYTDLP_VERSION=%s\n' "$lines" "$1" > .env
}

database() { docker compose "$@" python -c "
import os, sqlite3
live, copy = '/data/dulidan.db', '/data/before-update.db'
if '$action' == 'save':
    if os.path.exists(copy): os.remove(copy)
    sqlite3.connect(live).execute('VACUUM INTO ?', [copy])
elif os.path.exists(copy):
    for end in ('-wal', '-shm'):
        if os.path.exists(live + end): os.remove(live + end)
    os.replace(copy, live)
"; }

install_timer() {
    folder=$(pwd)
    sudo tee /etc/systemd/system/dulidan-music-update.service >/dev/null <<UNIT
[Unit]
Description=Update Dulidan Music
Wants=network-online.target
After=network-online.target docker.service

[Service]
Type=oneshot
User=$(id -un)
ExecStart="$folder/scripts/update.sh"
UNIT
    sudo tee /etc/systemd/system/dulidan-music-update.timer >/dev/null <<UNIT
[Unit]
Description=Update Dulidan Music regularly

[Timer]
OnCalendar=*-*-* 04,10,16,22:00:00
RandomizedDelaySec=30min
Persistent=true

[Install]
WantedBy=timers.target
UNIT
    sudo systemctl daemon-reload
    sudo systemctl enable --now dulidan-music-update.timer
    say "Automatic updates are on. Log: journalctl -u dulidan-music-update"
}

update() {
    docker info >/dev/null 2>&1 || { say "Docker is not running."; exit 1; }
    git_dir=$(git rev-parse --absolute-git-dir)
    exec 9> "$git_dir/dulidan-update.lock"
    if command -v flock >/dev/null && ! flock -n 9; then say "An update is running."; exit 0; fi

    commit=$(git rev-parse HEAD)
    version=$(read_version)
    git fetch --quiet || say "The repository cannot be reached."
    target=$(git rev-parse '@{u}')
    # Own commits stay as they are.
    git merge-base --is-ancestor "$commit" "$target" || target=$commit
    latest=$(curl -fsS --max-time 30 https://pypi.org/pypi/yt-dlp/json |
        grep -o '"version": *"[0-9.]*"' | head -n 1 | tr -cd '0-9.') || true
    latest=${latest:-$version}

    if [ "$commit $version" = "$target $latest" ]; then say "Everything is up to date."; exit 0; fi
    if [ "$target $latest" = "$(cat "$git_dir/dulidan-bad" 2>/dev/null)" ]; then
        say "The new version did not start last time, waiting for the next one."
        exit 0
    fi

    say "Updating to $(git rev-parse --short "$target") with yt-dlp ${latest:-as delivered}"
    git merge --quiet --ff-only "$target" || { say "Changed files are in the way."; exit 1; }
    write_version "$latest"
    if ! docker compose build --pull; then
        git reset --quiet --keep "$commit"
        write_version "$version"
        say "The new version could not be built, the old one keeps running."
        exit 1
    fi
    action=save database exec -T backend || say "No copy of the database, the app is not running."
    if docker compose up -d --wait --wait-timeout 300; then
        rm -f "$git_dir/dulidan-bad"
        # Only images of this app that no longer have a name.
        docker image prune --force --filter label=app=dulidan-music >/dev/null
        say "Done."
        exit 0
    fi

    say "The new version does not start, going back."
    echo "$target $latest" > "$git_dir/dulidan-bad"
    git reset --quiet --keep "$commit"
    write_version "$version"
    docker compose build
    docker compose stop backend
    # An older version cannot open a database that a newer one has changed.
    action=restore database run --rm --no-deps -T backend
    docker compose up -d --wait --wait-timeout 300
    exit 1
}

# The script may replace itself while it runs, so the shell has to know all of it before.
case "${1:-}" in
    --install) install_timer ;;
    "") update ;;
    *) sed -n '2,7p' "$0"; exit 2 ;;
esac
exit
