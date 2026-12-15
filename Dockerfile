# syntax=docker/dockerfile:1
FROM python:3.13-slim

LABEL org.opencontainers.image.title="Didbaan" \
      org.opencontainers.image.description="Private shared budgets for people, couples, families and businesses, in Telegram and Bale" \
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

COPY didbaan/ ./didbaan/

# unprivileged user; /data holds the SQLite file (when no DATABASE_URL is set) and the chart font cache
RUN useradd --system --uid 10001 --no-create-home didbaan && mkdir /data && chown didbaan /data
USER didbaan
VOLUME /data

# alive = the database answers and the scheduler ticked within the last 3 minutes
HEALTHCHECK --interval=60s --timeout=15s --start-period=120s --retries=3 CMD ["python", "-m", "didbaan", "health"]

# the schema is created / upgraded automatically at start
CMD ["python", "-m", "didbaan"]
