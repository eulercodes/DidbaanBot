# syntax=docker/dockerfile:1
FROM python:3.12-slim

LABEL org.opencontainers.image.title="DidbaanBot" \
      org.opencontainers.image.description="Telegram budget bot on top of a Google Sheet" \
      org.opencontainers.image.source="https://github.com/eulercodes/DidbaanBot" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data \
    HOME=/data

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY bot/ ./bot/

# unprivileged user; /data is the only place the bot writes (state.json and the chart font cache)
RUN useradd --system --uid 10001 --no-create-home didbaan && mkdir /data && chown didbaan /data
USER didbaan
WORKDIR /app/bot
VOLUME /data

CMD ["python", "bot.py"]
