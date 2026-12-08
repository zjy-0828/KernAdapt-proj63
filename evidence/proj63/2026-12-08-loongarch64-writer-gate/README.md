# LoongArch64 writer-gate R3 cross-build and firmware boot attempt

Linux 6.18 built vmlinux.elf and vmlinux.efi from the same writer-gate R3 sources used for the RISC-V run. The cross compiler was kernel.org's x86-64 GCC 13.2.0 nolibc LoongArch toolchain. Its downloaded archive matched SHA-256 a8249471dab8c2eb1f1a011e3b662578d0b27b07dd099413361fe0cc7b8cbb14 in the publisher's sha256sums.asc. The build used CPUs 24 31. The generated config enables SMP, four CPUs, PROVE_LOCKING, and the project's mutex, rwsem, explicit thread-rwlock and reader-group PI options. ELF headers identify the executable and both compiled fixture objects as LoongArch. The build script checks the shared R3 source hash list before compiling both images.

One cold-boot attempt used isolated QEMU 7.2.22 TCG, la464, four CPUs and 1 GiB RAM. Its executable matched the Debian package's internal checksum. Debian EDK2 2025.02's QEMU_EFI.fd has a 16 MiB padded size, while QEMU 7.2's virt machine maps a 4 MiB BIOS. The input used its first 4 MiB after verifying every byte in the remaining 12 MiB was zero. Firmware printed DxeCore / DxeMain.c(580) ASSERT and the watchdog terminated QEMU. No Linux banner, kernel fixture or userspace marker was observed. The cause of the firmware status remains undetermined. This run establishes cross-build success only. It provides no LoongArch runtime PI, LockCoop, native spinlock, or performance result. Candidate E was outside this R3 source set.

To reproduce the build with the verified writer-gate R3 kernel tree and extracted cross toolchain, pass a new output directory:

```sh
CROSS_COMPILE="$TOOLCHAIN/bin/loongarch64-linux-" taskset -c 24-31 tests/proj63/loongarch64-writer-gate/build.sh "$R3_SOURCE" "$NEW_OUTPUT"
```

The compressed build transcript, final config, ELF headers, image hashes and raw firmware serial are included. The full kernel images and externally obtained tools remain build products.
