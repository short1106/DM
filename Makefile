# Operation without containers. `make start` runs the finished app, `make dev` is for working on it.
# HOST and PORT are read from the environment or .env.

PYTHON ?= python3.12
VENV := .venv
VITE := frontend/node_modules/.bin/vite
WEB := frontend/dist/index.html
# Must match the plugin version in backend/requirements.txt.
POT_IMAGE := brainicism/bgutil-ytdlp-pot-provider:2.0.2

export DEV_PORT ?= 5280
export API_PORT ?= 8280

.PHONY: start dev service setup browser cookies-login update pot test

start: setup $(WEB)
	@$(MAKE) --no-print-directory pot & \
	WEB_DIR=frontend/dist OPEN_BROWSER=1 exec $(VENV)/bin/python -m backend.serve

dev: setup
	@echo "Dulidan Music: http://localhost:$(DEV_PORT)  (stop with Ctrl+C)"
	@# A download waiting for an answer must not hold up Ctrl+C, unfinished files are discarded.
	@trap 'kill $$api $$web 2>/dev/null; (sleep 5; kill -9 $$api) 2>/dev/null & wait $$api $$web' EXIT; trap 'exit 0' INT TERM; \
	$(MAKE) --no-print-directory pot & \
	WEB_DIR= PORT=$(API_PORT) $(VENV)/bin/python -m backend.serve & api=$$!; \
	(cd frontend && exec node_modules/.bin/vite --open) & web=$$!; \
	while kill -0 $$api 2>/dev/null && kill -0 $$web 2>/dev/null; do sleep 1; done

setup: $(VENV)/.installed $(VITE)

$(VENV)/.installed: backend/requirements.txt backend/requirements-dev.txt
	@command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null || \
		{ echo "ffmpeg is missing. Install it with your package manager first."; exit 1; }
	@command -v $(PYTHON) >/dev/null || \
		{ echo "$(PYTHON) is missing. Any Python from 3.12 works: make dev PYTHON=python3"; exit 1; }
	$(PYTHON) -m venv $(VENV)
	$(VENV)/bin/pip install --quiet --disable-pip-version-check -r backend/requirements-dev.txt
	@touch $@

$(VITE): frontend/package-lock.json
	@command -v npm >/dev/null || { echo "Node.js with npm is missing."; exit 1; }
	cd frontend && npm ci --no-audit --no-fund
	@touch $@

$(WEB): $(VITE) frontend/index.html frontend/vite.config.ts $(shell find frontend/src frontend/public -type f)
	cd frontend && npm run build
	@touch $@

# Starts the app at boot, for Linux with systemd. Run it again after moving the folder.
service: setup $(WEB)
	sed -e "s|@USER@|$$(id -un)|" -e "s|@DIR@|$(CURDIR)|g" deploy/dulidan-music.service \
		| sudo tee /etc/systemd/system/dulidan-music.service >/dev/null
	sudo systemctl daemon-reload
	sudo systemctl enable dulidan-music
	sudo systemctl restart dulidan-music

# Optional: the browser that keeps the YouTube sign-in alive.
browser: $(VENV)/.browser

$(VENV)/.browser: $(VENV)/.installed backend/requirements-browser.txt
	$(VENV)/bin/pip install --quiet --disable-pip-version-check -r backend/requirements-browser.txt
	$(VENV)/bin/playwright install firefox
	@touch $@

# Sign in to YouTube once. Without a screen, this prints an address to open.
cookies-login: browser
	$(VENV)/bin/python -m backend.cookies.login

# The token service needs Docker. YouTube often answers without it, so it is not required.
pot:
	@if docker info >/dev/null 2>&1; then \
		docker start dulidan-pot >/dev/null 2>&1 || docker run -d --init --name dulidan-pot \
			-p 127.0.0.1:4416:4416 $(POT_IMAGE) >/dev/null || \
			echo "The PO token service did not start, continuing without it."; \
	else echo "Docker is not running, continuing without the PO token service."; fi

# yt-dlp has to keep up with YouTube, so this is the first thing to try when downloads fail.
update: setup
	$(VENV)/bin/pip install --quiet --disable-pip-version-check --upgrade "yt-dlp[default]"

test: setup
	$(VENV)/bin/pytest -q
