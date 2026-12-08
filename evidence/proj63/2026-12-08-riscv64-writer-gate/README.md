# RISC-V 64-bit, Linux 6.18, four-hart writer-gate compatibility

Three independent QEMU 6.2.0 TCG cold boots used the same RV64 Image and initramfs, OpenSBI 1.3, 512 MiB RAM and four harts. The host task affinity was CPUs 24-31. On each boot the kernel compatibility fixture completed 768 mutex updates, 384 ordinary rwsem writes and 384 explicit thread-rwlock writes, using two concurrent readers in the reader/writer tests. All four project PI settings, preemption and lockdep were enabled. The writer-gate oracle independently checked each of 216 state snapshots, 1,536 published generations and 6,144 checked payload reads per boot. Each boot reached a RISC-V userspace PID 1 and shut down. See boots.csv and the original compressed serials.

The source was the archived four-option writer-gate R3 kernel and its two in-tree fixtures. This cross-architecture run exercises the R3 lock implementation. The later typed slow-path candidate E and the LockCoop scheduler were not loaded in these boots. The read/write spinlock comparison covers the explicit sleepable thread interface. These results provide neither native spin/IRQ/BH PI coverage nor performance measurements.

The first boot built the same Image but omitted riscv_isa_fallback. QEMU 6.2 supplies a legacy device-tree ISA string. Linux 6.18 rejected the four hart nodes in setup_smp and stopped before the locking fixtures. The three accepted boots passed the documented kernel command-line switch. The pilot serial remains beside the accepted serials.

To repeat, use a separate output directory and the R3 source specified in tests/proj63/arm64-writer-gate/run.sh. Install or privately unpack the listed Ubuntu cross GCC 11.4, binutils, QEMU and OpenSBI packages. Make the binaries and their libraries available, set OPENSBI to generic/fw_dynamic.bin, and run:

```sh
taskset -c 24-31 tests/proj63/riscv64-writer-gate/run.sh "$R3_SOURCE" "$NEW_DIRECTORY"
```

The script checks source identity and invokes the existing writer-gate oracle with the RISC-V PID 1 marker. input-identities.txt identifies the actual generated binaries. The binary image and toolchain are external build products. The compressed build transcript covers the original build and ends with the first QEMU version banner. boots.csv is reconstructed from all three successful serials.
