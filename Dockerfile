# ─────────────────────────────────────────────────────────────
# Bulk Emails Bot — production image
# Small, fast-starting, runs as non-root, writable volume for SQLite.
# ─────────────────────────────────────────────────────────────
FROM python:3.11-slim

# Don't write .pyc, flush logs immediately
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install deps first (Docker layer caching)
COPY requirements.txt .
RUN pip install -r requirements.txt

# Then copy source
COPY . .

# SQLite file will live in /data (Fly volume mounts here, see fly.toml)
ENV DB_DIR=/data
RUN mkdir -p /data

# Non-root user for safety
RUN useradd -m -u 1000 bot && chown -R bot:bot /app /data
USER bot

# Webhook server port (Flutterwave + Google callbacks)
EXPOSE 8080

CMD ["python", "bot.py"]
