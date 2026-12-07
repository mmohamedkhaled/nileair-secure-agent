# syntax=docker/dockerfile:1
# Parser sandbox (C-29, RG-17, RG-19). Owner: Rinal. Runs intake's parser and OCR
# (python -m intake.parser.cli) on untrusted uploads. Compose runs it with no network,
# a read-only root filesystem, no capabilities, resource limits, no secret and no
# database role; the only writable places are /tmp (tmpfs) and the outbox volume.
ARG PYTHON_IMAGE=python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

FROM ${PYTHON_IMAGE} AS sandbox
# Tesseract with English and Arabic data (RG-17; M1 SC-03). From Debian's signed archive;
# the base image digest fixes the Debian release, and Trivy scans the result.
# apt-get upgrade applies Debian security fixes newer than the base image (remediation log
# RL-04: Trivy found HIGH CVEs in OpenSSL and zstd in the pinned base; the upgrade fixes them).
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-ara \
 && rm -rf /var/lib/apt/lists/*
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY requirements/runtime.txt /tmp/runtime.txt
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --require-hashes --no-deps -r /tmp/runtime.txt \
 && rm /tmp/runtime.txt
RUN useradd --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin parser
# Named volumes copy ownership from the image on first use: the exchange folders must
# belong to uid 10001 (intake and the sandbox), or results cannot be written.
RUN mkdir -p /inbox /outbox && chown 10001:10001 /inbox /outbox
COPY packages/ /app/packages/
COPY services/ /app/services/
COPY infra/sandbox/worker.py /app/worker.py
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app/packages:/app/services \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    NILEAIR_SERVICE=svc-parser-sandbox \
    NILEAIR_IN_SANDBOX=1 \
    NILEAIR_PARSER_OCR=tesseract \
    NILEAIR_SANDBOX_INBOX=/inbox \
    NILEAIR_SANDBOX_OUTBOX=/outbox
WORKDIR /app
USER 10001:10001
CMD ["python", "/app/worker.py"]

# CI only: the same image plus pytest, to run the T-29 canary inside the sandbox.
FROM sandbox AS verify
USER root
COPY requirements/dev.txt /tmp/dev.txt
RUN /opt/venv/bin/pip install --require-hashes --no-deps -r /tmp/dev.txt && rm /tmp/dev.txt
USER 10001:10001

# Default target: the sandbox itself.
FROM sandbox
