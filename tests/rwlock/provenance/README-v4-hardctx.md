# Isolated v4-hardctx test-only fixture revision (static review only)

No production addon changes, no full kernel tree changes, no builds, QEMU or
live test in this directory. Retain all v3b sources, three builds and the
original failed and preliminary raw logs. This is NOT a runtime pass.

## Inputs and exact output

- Previous directory: `/home/zhoujingyi/proj63-vm-stage1/dot-typed-reader-pi-1210`.
- Unchanged production patch `thread-rwlock-reader-pi-v2.patch` SHA-256
  `ab9e5961d0058b9979760914482c1817521cb0d85081079085e2cc11b63a2835`.
- Prior fixture v3b source
  `57d8aae95dde0f81576755bdb546ee17581818a730d3c557ea0bd45bb454beb7`,
  patch `ea3b9ae19d2d9869ac221b1eaf268fd0552ea9ecc93238d0a838274ca5740fa0`,
  README-v3b SHA `e092213c10cf2641f3be1be29f0c505bdf024e2d806f5f86d2fdbc15f9a82ea8`.
- New isolated directory: `/home/zhoujingyi/proj63-vm-stage1/dot-typed-reader-hardctx-1210`.
- New source `fixture-v4-hardctx.c` SHA
  `6396391ea3da865c05e58a9dffbf36df72b1a710369c938662959f8747d1d331`.
- New self-contained test-only patch `fixture-v4-hardctx.patch` SHA
  `f04d410e50289290ccebd32190b55c5bb0ccc125a6e22044587050369d217cc5`.
- Direct source diff `fixture-v3b-to-v4-hardctx.diff` SHA
  `01df7893bdfaedd42e73dc87823e904d6d77cdb0f2d147d6753317ee3451a9ea`.
- Static miniature `static-report.json` SHA
  `6b01d8d00842e88b03746b10347252c2fa13b1d4a4d5391dbff716dcc6f8d211`.
  Both patches dry-run and apply with zero fuzz or offset in a NEW miniature
  shadow copied from exact historical preimages; all five postimages match.
  The four non-fixture postimages are byte-identical to v3b; only the new
  test source changes. All nine historical prerequisite SHA and the old
  v3b/production artifacts were rechecked after static validation.

## Why the old control is invalid in this configuration

Preserve the actual v3b A raw rejection:
`../dot-typed-reader-runner-buffered-1210/typed-reader-abc-buffered-01/A.serial`
SHA `2d820c587db7c662bec6bc6ef81e69b004b180c6f8956914767d5cc928f9f6f6`.
Its wrapper fully qualified six CPUs, CPU0 controller, panic-on-oops,
console loglevel7, SCX never enabled, and lockdep before=1. All actual A
2-/3-reader case witnesses completed. In the true CPU5 hard IPI callback,
lockdep reported [BUG: Invalid wait context] on raw_hard_control {3:3} in
context {2:2}, _raw_read_lock -> hard_fn, then disabled debug_locks.
The fixture emitted its DONE but the wrapper rejected the arm; B/C were
not launched. This is a real failed run and cannot be accepted or cherry picked.

Exact source from the actual v3b build lab
`../dot-typed-reader-build-v3b-20261210T170432Z-v4/source`:
all A/B/C configs have PREEMPT_RT=n but PROVE_LOCKING=y,
LOCKDEP=y and PROVE_RAW_LOCK_NESTING=y.
- `lib/Kconfig.debug:1413–1420` raw spin nesting checking enforces
  PREEMPT_RT-compatible nesting rules, and defaults on for ARCH_SUPPORTS_RT.
  SHA 3256fb5b03da7d5460587d21351048a47a948ceaac9b85f9329491dcaab9062e.
- `include/linux/lockdep_types.h:18–28`: LD_WAIT_SPIN=2 and LD_WAIT_CONFIG=3
  are distinct with that actual configuration. SHA
  46a38bae728ff9956b635089f9bd8170ae73354de3f82158012c357bb8c75cb0.
- `include/linux/rwlock_types.h:8–13`: the ordinary DEFINE_RWLOCK maps to
  LD_WAIT_CONFIG even on this non-RT kernel; SHA
  6a2732d4a34602cfb0a51d7022d04cd40d89d94157b7fff6882a371ba5b9cfc9.
- `kernel/locking/lockdep.c:4780–4796,4852–4900`: a real non-threaded
  hard IRQ allows LD_WAIT_SPIN only, softirq allows LD_WAIT_CONFIG,
  and acquiring outer3 while current inner2 is invalid. The diagnostic
  explicitly calls debug_locks_off. SHA
  4520a5b1331c3617351ac6bf258e6d869be23e68267e63f999e14e94db6c293b.
- `include/linux/spinlock_types_raw.h:29–34`: DEFINE_RAW_SPINLOCK has
  LD_WAIT_SPIN. SHA
  ac3a04935e8ccd0e5a76669cc7c792bbfb5b0f0681834ace6583dc7a2b0020d2.
  `Documentation/locking/locktypes.rst:235–240` identifies raw_spinlock_t
  as the strict spinning primitive for low-level IRQ work.

This explains v3b's true diagnostic without attributing it to the reader-PI
algorithm. Historical ordinary non-RT native rwlock IRQ/BH exercises remain
separate evidence for their original build/config; do not transfer their
scope to this strict RT-compatible nesting configuration.

## New scope and no test weakening

Keep the production addon and test Kconfig/Makefile exactly unchanged.
All previous A/B/C typed cases, CPU placement, writer gate and/ or guard
edge, actual priority/class, selected slots/overflow, restored priority,
distinct legacy type check, exclusion, reacquire, and all strict debug
configuration and raw-log gates remain. Change only the incompatible context
control to two correctly typed independent native locks:

1. True CPU5 hard IRQ (synchronous IPI) uses `DEFINE_RAW_SPINLOCK`.
   Observe in_hardirq and interrupts disabled before the lock, actual
   raw_spin_lock/held state and interrupts disabled inside, failed
   raw_spin_trylock while held, protected value becomes67, actual unlock
   and unlocked state. No sleeping, no printk while held, no lockdep class
   override, no fake IRQ annotation. The failed same-lock try is an
   exclusive raw-spin negative, NOT a reader/writer test.
2. Timer softirq keeps the independent ordinary native rwlock_t:
   write_lock_bh, failed read_trylock under exclusive write, protected
   value67→68, write_unlock_bh, real softirq witness. This is the same old
   softirq path, with no typed PI or shared lock data.
3. Explicit thread-context A uses genuine ordinary native rwlock_t for
   2/3 reader exclusion, as before. B/C use the same matched rwsem
   backend, only selected-reader guards differ.

No native rwlock_t hard-IRQ success, transparent PI for arbitrary native
rwlock_t, PREEMPT_RT implementation, all-reader donation, production
absolute latency, or cancellation in the new typed API is claimed.
Do not disable or weaken LOCKDEP/PROVE_LOCKING/PROVE_RAW_LOCK_NESTING,
relabel wait types, suppress warnings, or use a private arch lock to bypass
lockdep. A future runtime failure remains a failure.

## New exact RAW witness schema

All old v3b non-RAW fields, counts, order and gates in README-v3b are
unchanged. Diagnostic raw records (after both case joins) now use:

`P63TR_RAW hard_kind=raw_spinlock soft_kind=native_rwlock hard=%d irq_off=%d hard_held=%d hard_irq_held=%d hard_try=%d hard_released=%d soft=%d soft_try=%d hard_value=%d soft_value=%d hard_lock=%px soft_lock=%px`

Require the two kind literals exactly; hard=1, irq_off=1, hard_held=1,
hard_irq_held=1, hard_try=0, hard_released=1; soft=1, soft_try=0;
hard_value67, soft_value68; distinct nonnull lock addresses.
DONE remains `P63TR_DONE cases=2 raw=1 legacy=1` and now explicitly
summarizes the mixed hard raw-spin + soft native-rwlock control, NOT a
hard-IRQ native rwlock result. Test parser must be a new frozen revision;
do not apply old v3b parser to this new raw schema.

Rebuild in a NEW isolated source tree only after independent review, with
the same exact historical eight patch/install sequence, complete reconstructed
postimage verification and unchanged production patch; apply only
fixture-v4-hardctx.patch instead of the previous fixture patch. Recheck all
nine prerequisites and byte-identical production/Kconfig/Makefile postimages.
A/B/C remain the same actual macros and strict debug flags, including
PROVE_RAW_LOCK_NESTING=y; all kernels must have fresh verified identities.

The reviewed buffered guest scripts can be reused byte-identically only
after a new candidate manifest and runner/parser identities are frozen.
Same six-CPU TCG/CPU0 control, one write, lockdep before/after=1, SCX disabled
and enable_seq=0, raw WARN/BUG/Oops rejection, absolute bounded host timeout,
no retry/reuse, and all typed stage checks remain required. No build/run is
authorized by this static fixture note.
