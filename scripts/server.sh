#!/bin/sh
# Sets up Dulidan Music on a fresh Debian, Ubuntu or Raspberry Pi OS (64-bit), so that it runs
# without your PC: Docker, the app, automatic updates and an HTTPS address from Tailscale.
# Running it again is safe.
#
#   server.sh            only your own devices with Tailscale can open the app
#   server.sh --public   everybody with the address can open it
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

main() {
    case "${1:-}" in
        "" | --public) mode=${1:-} ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
    folder=${DULIDAN_DIR:-$HOME/dulidan-music}
    repository=${DULIDAN_REPOSITORY:-https://github.com/short1106/dm.git}
    sudo=$([ "$(id -u)" = 0 ] || echo sudo)

    $sudo apt-get update -qq
    $sudo apt-get install -y -qq ca-certificates curl git >/dev/null
    [ -d "$folder/.git" ] || git clone "$repository" "$folder"
    cd "$folder"
    # The app itself listens on this machine only, Tailscale passes the visitors on.
    [ -f .env ] || echo "HOST=127.0.0.1" > .env
    if [ "$mode" = --public ]; then ask_who_may_enter; fi

    command -v docker >/dev/null || curl -fsSL https://get.docker.com | $sudo sh
    $sudo systemctl enable --now docker
    if [ -n "$sudo" ]; then sudo usermod -aG docker "$(id -un)"; fi
    $sudo docker compose up -d --build --wait
    scripts/update.sh --install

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
