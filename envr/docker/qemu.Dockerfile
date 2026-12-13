# SPDX-License-Identifier: MIT
ARG BUILDER=kernadapt-mixed11:local
FROM ${BUILDER}
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends qemu-system-x86 seabios \
    && qemu-system-x86_64 --version
COPY mixed.py /opt/proj63/envr/qemu/mixed.py
ENTRYPOINT ["python3","-B","/opt/proj63/envr/qemu/mixed.py","/artifacts","/runs/boot"]
