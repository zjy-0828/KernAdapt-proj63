# SPDX-License-Identifier: MIT
# New x86-64 mixed-arm reproduction harness. The root Dockerfile remains legacy rwsem replay.
ARG BASE_IMAGE=ubuntu:22.04
FROM ${BASE_IMAGE}
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash gcc gcc-11 build-essential binutils bison flex bc dwarves libelf-dev \
    libssl-dev zlib1g-dev pkg-config coreutils findutils diffutils gawk grep sed \
    file patch tar xz-utils gzip perl python3 python3.10 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/proj63
COPY patches/proj63/ordinary-mutex-pi.patch patches/proj63/ordinary-rwsem-pi.patch ./patches/proj63/
COPY tests/proj63/mixed-vm/ ./tests/proj63/mixed-vm/
COPY tests/proj63/mutex-vm/guest-init tests/proj63/mutex-vm/guest.config tests/proj63/mutex-vm/analyze.py tests/proj63/mutex-vm/run.py tests/proj63/mutex-vm/chain_checks.py ./tests/proj63/mutex-vm/
COPY docker/mixed11/ ./docker/mixed11/
COPY evidence/proj63/2026-12-12-mixed11/ ./evidence/proj63/2026-12-12-mixed11/
RUN mkdir -p /mixed-source /inputs /job /b3in && touch /inputs/linux-6.18.tar.xz /b3in/busybox && cp tests/proj63/mutex-vm/guest-init /b3in/guest-init
ENV PYTHONDONTWRITEBYTECODE=1 LC_ALL=C LANG=C TZ=UTC0
ENTRYPOINT ["/bin/bash","/opt/proj63/docker/mixed11/entry.sh"]
