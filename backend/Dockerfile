FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend backend
RUN useradd --create-home app && mkdir /data /cache /cookies && chown app:app /data /cache
USER app
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data CACHE_DIR=/cache COOKIES_DIR=/cookies
EXPOSE 8000
# One worker: download jobs and pending logins are shared in memory. Access logs stay off
# because stream URLs can carry a token.
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", \
     "--timeout-graceful-shutdown", "2"]
