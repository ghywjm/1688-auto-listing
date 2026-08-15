FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AUTO_LISTING_PROJECT_ROOT=/app \
    AUTO_LISTING_HOST=0.0.0.0 \
    AUTO_LISTING_PORT=4060

WORKDIR /app

RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid appuser --no-create-home appuser

COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m pip install --no-cache-dir .

RUN mkdir -p /app/output /app/inputs /app/config \
    && chown -R appuser:appuser /app

USER appuser
EXPOSE 4060

CMD ["auto-listing", "serve", "--host", "0.0.0.0", "--port", "4060"]
