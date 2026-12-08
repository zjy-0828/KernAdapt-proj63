# rwsem archive repair and reproduction

Restored 25 tracked inputs at 786b566, compared each byte with the sibling development tree and the staged Git object. Stage 3 SHA256SUMS verified all 57 entries. A clean shallow file-transport clone of e884e87 and the candidate both replayed 9 functional and 18 latency boots and ran a new native-host x86-64 QEMU TCG boot with PROJ63_DEMO_CPUS=24-29. Both used the lab QEMU runtime and the archived kernel and initrd. Each boot JSON records the command, inputs, time, exit and serial hash. These are functional demonstrations, not performance measurements.

All 43 top-level evidence manifests verified. The additional observer manifest passed. Two nested ARM64 manifests identify historical build products: their Image and initramfs.cpio are absent from the Git checkout. The original arm64/R3/{on,off} lab outputs each passed their own four-entry manifest. An x86-64 demonstration does not validate these target builds.

Clean host-side make build smoke passed. Docker and Podman were unavailable in the test distribution. No clean container build was verified.
