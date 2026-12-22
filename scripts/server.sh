#!/bin/sh
# Puts Dulidan Music online on a fresh Ubuntu or Debian server: Docker, the app with accounts,
# HTTPS for your address and automatic updates. Running it again is safe, it offers the previous
# answers.
set -eu

fail() { echo "$*" >&2; exit 1; }

saved() { [ ! -f .env ] || sed -n "s/^$1=//p" .env | tail -n 1; }

save() {
    grep -v "^$1=" .env > .env.new || true
    echo "$1=$2" >> .env.new
    chmod 600 .env.new
    mv .env.new .env
}

# The script itself can arrive through a pipe, so the answers come from the terminal.
ask() {
    previous=$(saved "$1")
    while :; do
        printf '%s%s: ' "$2" "${previous:+ [$previous]}" > /dev/tty
        read -r answer < /dev/tty || fail "No answer."
        answer=$(printf '%s' "${answer:-$previous}" | tr -d '[:space:]')
        [ -z "$answer" ] || break
    done
}

is_secret_key() {
    case $1 in
        sb_secret_*) return 0 ;;
        eyJ*) ;;
        *) return 1 ;;
    esac
    payload=$(printf '%s' "$1" | cut -d. -f2 | tr '_-' '/+')
    while [ $((${#payload} % 4)) -ne 0 ]; do payload="$payload="; done
    printf '%s' "$payload" | base64 -d 2>/dev/null | grep -q service_role
}

configure() {
    [ -f .env ] || (umask 077 && : > .env)

    ask PUBLIC_DOMAIN "Address of the app, for example my-music.duckdns.org"
    domain=$(printf '%s' "$answer" | sed 's|^[a-z]*://||; s|/.*$||' | tr '[:upper:]' '[:lower:]')
    case $domain in *.*) ;; *) fail "'$domain' is not a complete address." ;; esac
    save PUBLIC_DOMAIN "$domain"
    case $domain in *.duckdns.org) point_duckdns ;; esac

    ask SUPABASE_URL "Supabase project URL, https://....supabase.co"
    url=${answer%/}
    case $url in https://*) ;; *) fail "The project URL has to start with https://" ;; esac
    save SUPABASE_URL "$url"

    ask SUPABASE_ANON_KEY "Supabase publishable key (or anon key)"
    if is_secret_key "$answer"; then
        fail "This is the secret key. It must not be used here, take the publishable key."
    fi
    save SUPABASE_ANON_KEY "$answer"

    ask ADMIN_EMAIL "Your e-mail address, this account becomes the administrator"
    save ADMIN_EMAIL "$answer"

    save AUTH_PROVIDER supabase
    save COMPOSE_PROFILES public
    # Only Caddy is reachable from outside.
    save HOST 127.0.0.1
}

# The token is used here once and stored nowhere.
point_duckdns() {
    printf 'DuckDNS token (not shown, empty if the address points here already): ' > /dev/tty
    stty -echo < /dev/tty
    trap 'stty echo < /dev/tty' EXIT INT TERM
    read -r token < /dev/tty || true
    stty echo < /dev/tty
    trap - EXIT INT TERM
    echo > /dev/tty
    [ -n "$token" ] || return 0
    # Through standard input, because other users can see the arguments of a command.
    result=$(printf 'url = "https://www.duckdns.org/update?domains=%s&token=%s&ip="\n' \
        "${domain%.duckdns.org}" "$token" | curl -fsS --ipv4 --config -) || result=
    [ "$result" = OK ] || fail "DuckDNS did not accept this. Check the address and the token."
}

# Asks Caddy directly. Its certificate only arrives if the ports are open from outside.
is_online() {
    for _ in $(seq 24); do
        curl -fsS -o /dev/null --max-time 5 --resolve "$domain:443:127.0.0.1" \
            "https://$domain/api/health" 2>/dev/null && return 0
        sleep 5
    done
    return 1
}

main() {
    folder=${DULIDAN_DIR:-$HOME/dulidan-music}
    repository=${DULIDAN_REPOSITORY:-https://github.com/short1106/dm.git}
    sudo=$([ "$(id -u)" = 0 ] || echo sudo)

    $sudo apt-get update -qq
    $sudo apt-get install -y -qq ca-certificates curl git >/dev/null
    command -v docker >/dev/null || curl -fsSL https://get.docker.com | $sudo sh
    $sudo systemctl enable --now docker
    if [ -n "$sudo" ]; then sudo usermod -aG docker "$(id -un)"; fi

    [ -d "$folder/.git" ] || git clone "$repository" "$folder"
    cd "$folder"
    configure
    $sudo docker compose up -d --build --wait
    scripts/update.sh --install

    echo "Waiting for the certificate ..."
    if is_online; then
        echo "Dulidan Music is online: https://$domain"
        echo "Create your account there first, with $(saved ADMIN_EMAIL)."
    else
        echo "The app runs, but there is no certificate for https://$domain yet." >&2
        echo "Open the ports 80 and 443 in the network settings of your provider and check that" >&2
        echo "the address points to this server. Caddy keeps trying, nothing has to be restarted." >&2
        exit 1
    fi
}

[ -n "${DULIDAN_SOURCED:-}" ] || main "$@"
