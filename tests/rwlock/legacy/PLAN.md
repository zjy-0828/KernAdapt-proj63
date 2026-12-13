# Isolated V5 legacy ordinary task-context regression plan (static only)

No run, guest pack, kernel rebuild, or performance claim has been made. This directory
contains only a plan, controller source, and manifest. The original V5 successful
typed-reader evidence and the previous failed evidence are not altered.

## Exact approved scope

The unchanged V5 task-context translation units provide two independent, one-shot
module-parameter entry points. The new controller validates a single explicit cmdline
fixture value and resolves it to one of exactly two literal paths:

- typed-action: /sys/module/proj63_typed_action/parameters/run
- rwsem-fifo: /sys/module/proj63_rwsem_fifo/parameters/run

The mixed legacy functional fixture is excluded. Do not invoke it, add IRQ tests, or
reuse the earlier integration guest. There is no old independent kernel mutex
fixture in V5. Do not claim a mutex or IRQ regression result.

Each entry is invoked in a separate fresh guest, once, by the CPU0-bound BusyBox
shell. The same controller checks kernel release 6.18.0, online CPUs 0-5, actual
controller CPU list 0, panic_on_oops=1, console level >=7, printk_devkmsg=on,
SCX disabled/enable_seq=0, and debug_locks=1 before/after. It preserves all
existing safety gates. It only reads RT runtime and period sysctls, records them
before and after, and demands equality; no sysctl writes or configuration changes.
Scope is normal legacy functional behavior only, not an optimization or speed test.

## Actual preserved source and configuration prerequisites

V5 build is dot-typed-reader-build-hardctx-20261210T182932Z-v5, result
169e8230a18b3023b09d7b9dd2e41472d4cf953c0e5327dd99529c4047cd1903, status
three_builds_complete_not_live, source tree metadata
1bf4cbfb2c7a58fd0b713a5ebe4a312437fd9e8ad552b3df0f59f85d5ba72dab,
aggregate 3d7ee47c5d0167ec9f980b482be024a5b69f787ec2282ff1b833ee5fc78d8381.
The old and new full typed-reader A/B/C results remain separate.

| arm | unchanged config | V5 bzImage |
|---|---|---|
| A | c6ba30c9f8d446b64f12322d51e8e96b9f6f4a7bad89cf5859556697de8ca0c9 | f4c980825e06e16f0b7b7c68a798f1653ffd5ad0d2572fb90af7393c0c4915e4 |
| B | 5e122ef213e38eeb1644a4559581135ed78cf29b16445553696259000ad29f3d | 3c2a38ef9c2b0a3082e6bbee4cfa1ee3075e01c2e4b53b32fc6f37c14f4fc243 |
| C | 8d3e0a2b8a218053034dce2d4372c43bd1eb10ad56a6ae2a55a17f81c8e6718f | 517d313f2785121399a3f8ca0887223b1462767253d70626e20b5f970011868a |

All A/B/C: non-PREEMPT_RT, NR_CPUS=6, PROVE_LOCKING and PROVE_RAW_LOCK_NESTING=y,
RWSEM_PI and RWSEM_READER_PI=y, SCX compiled but not enabled. B/C only differ in
new typed reader PI; A uses existing native typed backend. These source hashes
are exact ordinary task-context fixtures already linked into all V5 arms:

- kernel/locking/proj63_typed_action.c:
  f786601b0cacf8602cf804b0a5d53ffccb648ece9c4768bffdb24ba792a14af3
- kernel/locking/proj63_rwsem_fifo.c:
  686a8aa3750437bd74b46e251365e967ac1ef6392747b7eb881abd18f7deef36

## Proposed future static and live gate (not authorized here)

A separate independent parser and runner still need preparation/review before
packing or launch. The proposed runner must adapt the vetted V5 lifecycle only:
same six-CPU historical TCG/max, 1536M, HPET, taskset 12,14,16,18,20,22, 150s
absolute per boot, explicit safe fixture and arm identities, one trigger per boot,
fresh output, shared lease, no fallback/retry. Six boots only: A/B/C typed-action,
then A/B/C rwsem-fifo. Stop on the first failure and preserve complete raw serial,
argv, per-arm result and summary. Require external and inner checks and exact
hashes of source/image/config/parser/controller/manifest/CPIO. No host or guest
safety configuration modification. The former Stage4 integration guest changes
RT throttling and enables SCX; it is not this new scope.

Outer marker contract: exactly one P63RUN_BOOT with id, arm, fixture, release;
P63RUN_ENV with cpus/controller/panic_on_oops/console_loglevel/devkmsg/scx/
enable_seq/rt_runtime_us/rt_period_us; P63RUN_LOCKDEP before debug_locks=1;
P63RUN_TRIGGER_BEGIN with literal fixture/path/value=1; fixture-specific records;
P63RUN_TRIGGER_END with same fixture rc=0; P63RUN_LOCKDEP after debug_locks=1;
P63RUN_ENV_FINAL equal to before; P63RUN_SHUTDOWN clean=1. Require actual
kernel console timestamped witnesses, full raw, successful shutdown/exit, no
WARN/BUG/lockdep/timeout/fail, no cross-fixture output, no omitted negative result.

Typed-action: exactly four P63T_ACTION trials (0-3) plus 24 P63T_WAITER
records (six unique slot/actor identities per trial) and one DONE trials=4.
pi=0 for A, pi=1 B/C. Every waiter uses ordinary SCHED_NORMAL/fair priority
120, no FIFO donation claim. Require role/lock/backend consistency and
all acquisition/release ordering; actual contending request before owner
work_end in each trial. B/C require observed ordinary sleep while owner holds;
A uses a raw spinning backend and must not be claimed to sleep. Compare
acq>=work_end (before unlock), not acq>=owner released (after unlock). Owner and
rival work/hash/timings are not fixed across runs; record but no performance
inference or cross-arm ratios. The scope is legacy writer correctness only.

Rwsem-fifo: exactly eight P63RW_FIFO trial records (0-7, high is reader on odd
trials, writer on even trials), one DONE trials=8. All arms have ordinary
RWSEM_PI=y; selected subject is a plain anonymous DECLARE_RWSEM, not the new
typed reader bank. Require base/before/after=120, waiting=19, classes
fair(1)->RT(3)->fair(1), unique low/high identities, sem/sample consistency,
valid req/release/work/pre-unlock/acquire ordering and deterministic fixed work
checks (low_chk=3777572519, med_chk=4054221959 from the source u32 recurrence).
This is an actual writing-owner priority donation/restoration regression;
not a reader-bank, old typed FIFO, native-vs-PI, IRQ, or performance test.

Static preparation only. The manifest is candidate-labeled V5 and exactly nine
members; do not pack it until explicit separate approval. Do not alter the old
CPIO/report or re-label historical results. No runtime claim is made.
