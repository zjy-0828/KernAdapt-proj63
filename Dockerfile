# The full Python image includes gcc, libc headers and GNU Make.
ARG BASE_IMAGE=docker.io/library/python:3.11-bookworm
FROM ${BASE_IMAGE}
WORKDIR /opt/kernadapt
ENV PYTHONDONTWRITEBYTECODE=1
# Evidence archives carry producer UIDs. Replay verifies bytes and hashes.
ENV TAR_OPTIONS=--no-same-owner
COPY Makefile ./
COPY scripts/ scripts/
COPY src/ src/
COPY tests/ tests/
COPY evidence/proj63/2026-12-07-route-stage3/ evidence/proj63/2026-12-07-route-stage3/
RUN make build && make smoke && make replay-proj63-rwsem
CMD ["make", "replay-proj63-rwsem"]
