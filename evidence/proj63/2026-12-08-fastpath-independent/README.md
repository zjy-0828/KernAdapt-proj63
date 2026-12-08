# Independent exact D/E cold-boot replication

All 16 planned boots passed the original strict mutex-fastpath analyzer. No boots were omitted or retried. The original fast1208 guest-perf, exact.cpio and PI bzImage were used without modification; both executables are selected by the same guest init. CPU affinity of the running QEMU process was verified as 16-23. Other host jobs could run on other logical CPUs. Four x86 QEMU TCG vCPUs, HPET, 1536 MB, 16 sequential cold boots. Each DEED block contains two adjacent pairs (DE, ED); four blocks give eight pairs with balanced order. The prior fast1208 boots do not contribute observations.

| Measure | D boot median [min, max] | E boot median [min, max] | Paired E-D median [min, max] | E faster pairs |
|---|---:|---:|---:|---:|
| Uncontended lock/unlock pair (us) | 11.738 [6.812, 14.002] | 1.965 [1.210, 3.031] | -9.417 [-12.791, -5.549] | 8/8 |
| FIFO inversion request to acquire, within-boot median (ms) | 3.102 [1.478, 5.692] | 2.878 [1.719, 9.392] | +0.061 [-3.385, +6.410] | 4/8 |
| FIFO inversion within-boot maximum (ms) | 7.426 [4.022, 12.210] | 6.854 [2.769, 27.305] | -0.764 [-3.703, +19.618] | 5/8 |

Each boot measured five batches of 10,000 ordinary lock/unlock pairs on the same private mutex and eight independent fixture trials using the original ordinary FIFO inversion workload. Each of the 128 inversion trials passed base/effective/restored priority 120/19/120. The independent unit for pairing is the cold boot. Arm columns summarize eight boots. The paired column subtracts the two boot statistics in each pair before summarizing. These group medians and paired medians need not have the same sign.

Uncontended time improved in every pair; median paired percentage change -81.19% [min -91.36%, max -73.22%]. The inversion median had paired relative change +14.79% [-59.47%, +214.96%] and equal counts of direction. The largest individual E boot maximum was 27.305 ms. This run does not establish a consistent reduction or penalty for inversion latency or a tail bound. The combined E has a different observation site and two scheduler switches. The comparison cannot isolate their contributions by itself. The previous single-switch ablation is an independent experiment.

Artifact identities and replay:

* Kernel ac60bbe0aef27c38b284d9885b4fff33ce2ff5751871f60c0220283f1690a9fd; also archived under 2026-12-08-nest-idle-prev/inputs.tar.gz as performance.bzImage.
* Guest 063848a4b90abd6fa1a25cb49f523ddf5238a05b13aab49c78df28bfe0a7c432 (exact.cpio.gz decompresses to this digest).
* D a1dd7eef3c3ccd5ad53e22ca0a1892391dafca5cb961f6d98343f8b5fbf4c9af; E 64bf1dda7d5c5d42a5aa360528d8f65087e1ab87383796e895c7d9204502526e. Original routine and module path are in the parent fastpath experiment. The separate read-only blocker review quotes the relevant source paths and hashes.

```sh
e=evidence/proj63/2026-12-08-fastpath-independent
work=$(mktemp -d)
(cd "$e" && sha256sum -c SHA256SUMS)
tar -xzf "$e/raw.tar.gz" -C "$work"
python3 tests/proj63/mutex-fastpath/paired-review.py "$work" "$work/derived"
cmp "$work/derived/pairs.csv" "$e/pairs.csv"
cmp "$work/derived/summary.json" "$e/summary.json"
```

To rerun live, use tests/proj63/route-stage1/boot.py with the above frozen kernel and guest and the existing mutex-vm qemu tools. Pin the driver with taskset -c 16-23. For block-1 through block-4 use modes on, trace, trace, on and output names 01-on, 02-trace, 03-trace, 04-on; the two modes select D and E respectively. The guest prints the active executable digest; all three hook links, online/offline lifecycle, exact workload counts and eight trial priority snapshots are rechecked by the original analyze-perf.py.
