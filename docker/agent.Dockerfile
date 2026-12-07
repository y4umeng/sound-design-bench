FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLBACKEND=Agg

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        puredata-core \
        libsndfile1 \
        ffmpeg \
        sox \
        tmux \
        curl \
        ca-certificates \
        git \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.5.14 /uv /usr/local/bin/uv

WORKDIR /opt/sdb-src
COPY pyproject.toml README.md /opt/sdb-src/
COPY src/ /opt/sdb-src/src/

RUN uv pip install --system --no-cache ".[dsp]" \
    && rm -rf /opt/sdb-src

WORKDIR /workspace
RUN mkdir -p /workspace/subpatches /workspace/docs
