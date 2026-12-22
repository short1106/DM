#!/bin/sh
# Sets up Dulidan Music on a fresh Debian, Ubuntu or Raspberry Pi OS (64-bit), so that it runs
# without your PC: Docker, the app, automatic updates and an HTTPS address.
# Running it again is safe.
#
#   server.sh            only your own devices with Tailscale can open the app
#   server.sh --public   everybody with the address can open it, through Tailscale Funnel
#   server.sh --domain   the same under your own address, for example from DuckDNS, without
#                        Tailscale. The ports 80 and 443 have to be open.
set -eu

# Asks on the terminal, because the script itself may come through a pipe.
ask() {
    printf '%s ' "$1" >/dev/tty
    read -r answer </dev/tty
}

read_setting() { sed -n "s/^$1=//p" .env 2>/dev/null | tail -n 1; }

write_setting() {
    touch .env
    lines=$(grep -v "^$1=" .env || true)
    printf '%s\n%s=%s\n' "$lines" "$1" "$2" > .env
}

ask_who_may_enter() {
    # On the internet a stranger could be faster, so the administrator has to be known before.
    answer=$(read_setting ADMIN_EMAIL)
    until echo "$answer" | grep -Eq '^[^[:space:]@$#"'"'"']+@[^[:space:]@$#"'"'"']+$'; do
        ask "E-Mail deines Dulidan-Kontos (das Konto muss es schon geben):"
    done
    write_setting ADMIN_EMAIL "$answer"
    if [ -z "$(read_setting INVITES_REQUIRED)" ]; then
        ask "Darf sich jeder ein Konto machen? Bei n nur mit Einladung von dir. (j/n)"
        case "$answer" in
            j* | J*) write_setting INVITES_REQUIRED false ;;
            *) write_setting INVITES_REQUIRED true ;;
        esac
    fi
}

ask_domain() {
    domain=$(read_setting PUBLIC_DOMAIN)
    until echo "$domain" | grep -Eq '^[a-z0-9-]+([.][a-z0-9-]+)+$'; do
        ask "Adresse der App, zum Beispiel meine-musik.duckdns.org:"
        domain=$(printf '%s' "$answer" | sed 's|^[a-zA-Z]*://||; s|/.*$||' | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')
    done
    case "$domain" in *.duckdns.org) point_duckdns ;; esac
    write_setting PUBLIC_DOMAIN "$domain"
    write_setting COMPOSE_PROFILES public
    write_setting HOST 127.0.0.1
}

# The token is used here once and stored nowhere.
point_duckdns() {
    printf 'DuckDNS-Token (bleibt unsichtbar, leer lassen, wenn die Adresse schon hierher zeigt): ' >/dev/tty
    trap 'stty echo </dev/tty' EXIT
    trap 'exit 130' INT TERM
    stty -echo </dev/tty
    read -r token </dev/tty || true
    stty echo </dev/tty
    trap - EXIT INT TERM
    echo >/dev/tty
    [ -n "$token" ] || return 0
    # Through standard input, because other users can see the arguments of a command.
    result=$(printf 'url = "https://www.duckdns.org/update?domains=%s&token=%s&ip="\n' \
        "${domain%.duckdns.org}" "$token" | curl -fsS --ipv4 --config -) || result=
    if [ "$result" != OK ]; then
        echo "DuckDNS hat das abgelehnt. Prüfe Adresse und Token und starte noch einmal." >&2
        exit 1
    fi
}

# Asks Caddy directly. Its certificate only arrives if the ports are open from outside.
wait_for_certificate() {
    echo "Warte auf das Zertifikat ..."
    for _ in $(seq 24); do
        if curl -fsS -o /dev/null --max-time 5 --resolve "$domain:443:127.0.0.1" \
            "https://$domain/api/health" 2>/dev/null; then
            echo "Fertig. Dulidan Music ist online: https://$domain"
            return 0
        fi
        sleep 5
    done
    echo "Die App läuft, aber https://$domain hat noch kein Zertifikat. Öffne bei deinem Anbieter die" >&2
    echo "Ports 80 und 443 und prüfe, ob die Adresse auf diesen Server zeigt. Danach geht es von" >&2
    echo "allein weiter, du musst nichts neu starten." >&2
    exit 1
}

main() {
    case "${1:-}" in
        "" | --public | --domain) mode=${1:-} ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
    folder=${DULIDAN_DIR:-$HOME/dulidan-music}
    repository=${DULIDAN_REPOSITORY:-https://github.com/short1106/dm.git}
    sudo=$([ "$(id -u)" = 0 ] || echo sudo)

    $sudo apt-get update -qq
    $sudo apt-get install -y -qq ca-certificates curl git >/dev/null
    [ -d "$folder/.git" ] || git clone "$repository" "$folder"
    cd "$folder"
    # The app itself listens on this machine only, Tailscale or Caddy pass the visitors on.
    [ -f .env ] || echo "HOST=127.0.0.1" > .env
    case "$mode" in
        --domain) ask_domain; ask_who_may_enter ;;
        --public) ask_who_may_enter ;;
    esac

    command -v docker >/dev/null || curl -fsSL https://get.docker.com | $sudo sh
    $sudo systemctl enable --now docker
    if [ -n "$sudo" ]; then sudo usermod -aG docker "$(id -un)"; fi
    $sudo docker compose up -d --build --wait
    scripts/update.sh --install
    if [ "$mode" = --domain ]; then
        wait_for_certificate
        return
    fi

    command -v tailscale >/dev/null || curl -fsSL https://tailscale.com/install.sh | $sudo sh
    echo "Öffne die folgende Adresse und melde dich bei Tailscale an."
    $sudo tailscale up
    port=$(read_setting PORT)
    if [ "$mode" = --public ]; then
        echo "Erscheint gleich ein Link, öffne ihn und erlaube dort Funnel."
        $sudo tailscale funnel --bg "${port:-8080}"
        echo "Fertig. Dulidan Music ist über die https-Adresse oben für alle erreichbar."
    else
        $sudo tailscale serve --bg "${port:-8080}"
        echo "Fertig. Installiere Tailscale auf deinem Handy und öffne die https-Adresse oben."
    fi
}

main "$@"
