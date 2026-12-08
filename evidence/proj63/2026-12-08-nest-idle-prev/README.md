# LockNest idle previous CPU trial, 2026-12-08

Keep the candidate opt-in. Add `--nest-prefer-idle-prev` to try it; omit it for the original policy. On a valid, fresh, admitted anchor different from the previous CPU, the selector checks the waiter's allowed mask, atomically claims an idle previous CPU and dispatches there. An unsuccessful claim keeps the existing anchor policy. The earlier cpumask, age and maturity checks still apply. The decision is outside the lock implementation. It does not place FIFO or single-CPU kernel waiters in the EXT class.

## Mechanism evidence

In the 2026-12-07 nest-placement experiment all direct placements reached the selected anchor. The separate kernel-nest-boundary experiment found that the pinned FIFO/kernel-PI handoff did not call this selector. The new diagnostic reuses the two-private-lock fixture and instruments the new fallback reason (5). Before widening its mask the waiter starts on CPU2. The holder uses CPU1. The independent sched_switch stream supplies both last sleeping CPU and first CPU after the decision. Four four-vCPU x86-64 QEMU TCG cold boots in off/on/on/off order produced 32 real waits. The eight eligible off samples all moved 2 to 1. The eight eligible on samples all stayed on 2 after reason 5. The sixteen negative-mask samples stayed legal and matched their actual first CPU. Four changed-serial negatives are rejected. These diagnostic boots have a separate instrumented ELF. Their decision-to-first-run median for eligible observations was 519 us off and 440 us on (eight each). This fixture controls the starting CPU and has a 25 ms holder sleep. It is a mechanism test, not the application latency measurement.

## Timed ablation

All eight boots use the same ELF (64bf1dda7d5c5d42a5aa360528d8f65087e1ab87383796e895c7d9204502526e) and the same mutex-PI kernel (ac60bbe0aef27c38b284d9885b4fff33ce2ff5751871f60c0220283f1690a9fd). Both arms enable the typed mutex slow-site adapter, urgent PI gating and adaptive Nest with Q16/R4/C5. The sole command-line difference is the idle previous CPU flag. Each boot runs the existing Phase 4 single-thread control and four 3-second convoy windows, eight workers for contested windows. The critical work is 20/200 us and there are 0/2 interference workers. All schedulers attached, stayed enabled through the windows and exited cleanly. The first four boots overlapped a kernel build on the same host CPU set; those raw observations are retained in `perf`. The second four (`isolated`) started after that build and ran sequentially on CPUs 16-23. Other agents could still run on different host CPUs. In the following pairs, values are in order of occurrence within each arm (two observations per cell). P99 and P99.9 entries are histogram bucket upper bounds in us.

| Window | Off ops/s | On ops/s | Off P99 upper | On P99 upper | Off P99.9 upper | On P99.9 upper |
|---|---:|---:|---:|---:|---:|---:|
| solo | 16831 / 8794 | 17108 / 18435 | 16 / 128 | 32 / 8 | 512 / 1024 | 512 / 256 |
| short0 | 16151 / 11480 | 8474 / 8068 | 64 / 256 | 16384 / 16384 | 131072 / 262144 | 65536 / 65536 |
| short2 | 10324 / 6393 | 7494 / 9387 | 1024 / 65536 | 32768 / 16384 | 262144 / 262144 | 131072 / 131072 |
| long0 | 2985 / 2300 | 2790 / 2614 | 64 / 256 | 131072 / 131072 | 1048576 / 1048576 | 524288 / 524288 |
| long2 | 2092 / 1883 | 2653 / 2884 | 131072 / 131072 | 131072 / 131072 | 1048576 / 1048576 | 524288 / 524288 |

Long sections with two interfering threads improved throughput in both pairs and cut the P99.9 bucket by one level. The short no-interference workload lost throughput and its P99 moved to a much worse bucket in both pairs. Long no-interference P99 regressed as well. Keep the existing default. These are two fixed-order blocks in a TCG lab. Runtime anchor age and waiter-observed age do not identify actual holder critical-section duration or independently measure external interference. The existing prevcpu aggregate includes pre-existing fallback reasons. This data does not establish an automatic switching threshold.

## Integrated real-lock regression

One diagnostic functional kernel with the same revised ordinary mutex optimization includes ordinary mutex PI, rwsem writer PI, explicit thread rwlock PI and DETECT_HUNG_TASK_BLOCKER. Ordinary rwsem automatic reader PI and PROVE_LOCKING are off. Kernel SHA256 246d2ca3c9845e65ffecd6712f425d1c754a7e52dfdf4e9d8d6abda17026ae0a, config 1e46d872b5ec094f3df81c694dc2d7347f1f95130b94e0fcfa060bcf09be1f9b. This is a separate kernel from the four-vCPU timed ablation. A new sysfs trigger runs the existing mixed fixture after scheduler attachment. Actors and the controller retain their existing bindings and object/blocker/PI assertions.

Three six-vCPU cold boots (E, diagnostic D, diagnostic E) passed. Each boot had eight ordinary mutex FIFO, eight ordinary rwsem FIFO, six explicit thread rwlock FIFO handoffs and four explicit ordinary-owner work windows. Functional tests checked base/effective/restored priority, the actual mutex/rwsem class changes, complete typed traces with the original validator, and no double charging on shared backend objects. Three mixed cases per boot passed the original strict snapshot and action-order checker: mutex to rwsem, rwsem to mutex, cancellation/restoration. Two concurrent typed readers retain effective priority 120, the writer cannot enter until both leave, and the raw hard IRQ and softirq controls preserve their original semantics. During the two diagnostic boots the old D ELF (a1dd7eef3c3ccd5ad53e22ca0a1892391dafca5cb961f6d98343f8b5fbf4c9af) and E ELF use the same integrated kernel. D uses its original adapter, E enables the typed slowpath adapter, urgent gate and new Nest switch. The writer's realtime blocked-to-next-run durations were D 2878 us and E 3393 us; uninterrupted running from that return to task exit was D 2830 us and E 2517 us. Both resume on CPU3. Each is a single forced reader-drain case. The continuous runtime includes completion and task exit; it does not isolate CPU time inside the critical section. Jitter and the combined toggles preclude an attributed speedup.

## Replay

At the repository root:

```sh
e=evidence/proj63/2026-12-08-nest-idle-prev
w=$(mktemp -d)
(cd "$e" && sha256sum -c SHA256SUMS)
tar -xzf "$e/raw.tar.gz" -C "$w"
python3 tests/proj63/nest-idle-prev/audit.py "$w/placement" | cmp - "$e/placement.csv"
python3 tests/proj63/nest-idle-prev/negative.py "$w/placement/2-on/serial.txt" | cmp - "$e/negative.txt"
python3 tests/proj63/nest-idle-prev/windows.py "$w" | cmp - "$e/windows.csv"
for boot in full drain-D drain-E; do python3 tests/proj63/nest-idle-prev/functional-audit.py "$w/$boot"; done
python3 tests/proj63/nest-idle-prev/drain.py "$w" | cmp - "$e/drain.csv"
```

The inputs archive includes the three kernels, runnable root images and the exact D, E and diagnostic ELFs. Performance roots under isolated use the same contents as the timed batch apart from the generated manifest path. Each boot JSON records the commands and digests. The new run.py, perf.py and functional.py drivers accept explicit paths (`--help`); build-functional.sh takes the stage4 typed kernel lab, candidate mutex lab and a fresh output directory. Exact artifacts and bare serial output accompany the source. WSL BPF build uses tests/proj63/route-stage1/build-tool.sh with the repo, validated tools/sched_ext directory and a new output path.
