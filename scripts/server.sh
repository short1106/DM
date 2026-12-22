#!/bin/sh
# Sets up Dulidan Music on a fresh Debian, Ubuntu or Raspberry Pi OS (64-bit), so that it runs
# without your PC: Docker, the app, automatic updates and private access through Tailscale.
# Running it again is safe.
set -eu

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
    if [ ! -f .env ]; then
        # Anyone who can open the app can create an account, so it is only reachable through Tailscale.
        echo "HOST=127.0.0.1" > .env
    fi
    $sudo docker compose up -d --build --wait
    scripts/update.sh --install

    command -v tailscale >/dev/null || curl -fsSL https://tailscale.com/install.sh | $sudo sh
    echo "Open the following address and sign in, with the same account as on your phone."
    $sudo tailscale up
    port=$(sed -n 's/^PORT=\([0-9]*\).*/\1/p' .env | tail -n 1)
    $sudo tailscale serve --bg "${port:-8080}"
    echo "Dulidan Music is running. Install Tailscale on your phone and open the address above."
}

main "$@"
