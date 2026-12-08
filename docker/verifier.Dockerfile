FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLBACKEND=Agg \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    NUMBA_CACHE_DIR=/opt/sdb-verifier/numba_cache \
    PATH="/opt/sdb-verifier/bin:${PATH}"

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        puredata-core \
        libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.5.14 /uv /usr/local/bin/uv

WORKDIR /opt/sdb-src
COPY pyproject.toml README.md /opt/sdb-src/
COPY src/ /opt/sdb-src/src/

RUN uv venv /opt/sdb-verifier \
    && uv pip install --python /opt/sdb-verifier/bin/python --no-cache ".[dsp]" \
    && rm -rf /opt/sdb-src

WORKDIR /workspace
RUN mkdir -p /opt/sdb-verifier/numba_cache \
    && /opt/sdb-verifier/bin/python -c "import numpy as np; from sound_design_bench.metrics.dsp import compute_dsp_metrics; x = np.sin(2*np.pi*220*np.arange(48000)/48000); s = np.stack([x, x], axis=1); compute_dsp_metrics(s, s, 48000)"
