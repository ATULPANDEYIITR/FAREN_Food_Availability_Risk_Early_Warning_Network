FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FAREN_HOST=0.0.0.0 \
    FAREN_PORT=8000 \
    FAREN_DB_PATH=/app/data/faren.sqlite3

WORKDIR /app
RUN addgroup --system faren && adduser --system --ingroup faren faren
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && mkdir -p /app/data \
    && chown -R faren:faren /app
USER faren
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)" || exit 1
CMD ["faren"]
