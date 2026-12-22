FROM ubuntu:24.04
# Firefox keeps the YouTube session alive. The last line of packages shows it for the sign-in.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ffmpeg libatomic1 python3-venv \
        novnc websockify x11vnc xvfb \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
WORKDIR /app
COPY backend/requirements-browser.txt .
RUN pip install --no-cache-dir -r requirements-browser.txt
RUN playwright install --with-deps firefox && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# The update scripts set the latest version here, which rebuilds this step and nothing before it.
ARG YTDLP_VERSION=
RUN test -z "$YTDLP_VERSION" || pip install --no-cache-dir "yt-dlp[default]==$YTDLP_VERSION"
COPY backend backend
# User ID 1000 as before, so that existing volumes stay readable.
RUN (userdel --remove ubuntu 2>/dev/null || true) && useradd --uid 1000 --create-home app \
    && mkdir /data /cache /cookies && chown app:app /data /cache
USER app
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data CACHE_DIR=/cache COOKIES_DIR=/cookies
EXPOSE 8000
LABEL app=dulidan-music
# One worker: download jobs and pending logins are shared in memory. Access logs stay off
# because stream URLs can carry a token.
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", \
     "--timeout-graceful-shutdown", "2"]
