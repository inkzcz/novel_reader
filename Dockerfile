FROM python:3.11-slim

LABEL org.opencontainers.image.title="novel_reader" \
      org.opencontainers.image.description="轻量级本地小说/文档库管理与移动端护眼阅读器" \
      org.opencontainers.image.version="0.5.1"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    NOVEL_READER_NOVELS_DIR=/data/novels \
    NOVEL_READER_APP_DIR=/data/app \
    NOVEL_READER_PORT=8080 \
    NOVEL_READER_SCAN_ON_STARTUP=auto \
    NOVEL_READER_FILTER_FORUM_LINES=true \
    NOVEL_READER_OPENCC_MODE=tw2sp

WORKDIR /app

# Install lightweight CLI .doc text extractors only (no LibreOffice / browser bloat)
RUN apt-get update \
    && apt-get install -y --no-install-recommends antiword catdoc \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY app /app/app

RUN mkdir -p /data/novels /data/app/cache

VOLUME ["/data/novels", "/data/app"]
EXPOSE 8080

# Single-worker Uvicorn process for low CPU and memory footprint
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${NOVEL_READER_PORT:-8080} --workers 1 --no-access-log"]
