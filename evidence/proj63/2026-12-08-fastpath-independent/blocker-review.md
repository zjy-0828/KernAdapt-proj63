# Independent read-only review of the hung-task path

Checked the exact built Linux 6.18 source against the patched kernel and against the previous common acquire in the same source. No source changes were needed.

* In the non-DEBUG_LOCK_ALLOC ordinary mutex PI branch, mutex_lock keeps mutex_check_live, might_sleep, mutex_acquire_nest, the pi_blocked_on assertion and lock_acquired. Successful rt_mutex_try_acquire takes no blocker action. Its failure calls the new typed slowpath with the public struct mutex pointer.
* The helper sets BLOCKER_TYPE_MUTEX on that public lock, calls the existing rt_mutex_slowlock on its embedded rtmutex with no ww context and TASK_UNINTERRUPTIBLE, then clears the blocker. There is a single returning path. This matches the previous hung-task-enabled slow branch. The helpers write the encoded public pointer and type using WRITE_ONCE and clear it to zero. When the blocker config is off, both helpers are empty. The recorded identity is distinct from the private rtmutex backend pointer.
* The interruptible entry still delegates to the existing common code; the unchanged common slow path clears the blocker on return, including cancellation. DEBUG_LOCK_ALLOC uses its pre-existing nested entry. The new wrapper's contract applies to ordinary mutex_lock, not all these entry points.
* Functional corroboration is in the separate 2026-12-08-nest-idle-prev/raw.tar.gz. The integrated kernel config has DETECT_HUNG_TASK_BLOCKER=y and DEBUG_LOCK_ALLOC disabled. The existing mixed-vm checker verified mutex then rwsem, rwsem then mutex, and signal cancellation including the blocked-object identities and their final cleared state on the E ELF. This is separate from the timed kernel, where the perf guest measures elapsed time. No hung-task timeout or deliberately manufactured permanent deadlock test was run.

Reviewed source SHA256 values:

```text
363db3f9691f6e1ffd99ec261a1a9e03c9bba78271a14f097c0493ee272199db  /home/zhoujingyi/proj63-vm-stage1/fast1208/source/kernel/locking/rtmutex_api.c  (built kernel source)
6e1f8a712d725d97bd139df64a23c0f8391a43db858e9f11e7fc93840b2ef787  /home/zhoujingyi/proj63-vm-stage1/fast1208/source/kernel/locking/rtmutex.c  (PI core)
cefe7ef33814f1c04dc63e021fc6c811cd7f397c7d3fc52c5fc5aa888cb1f145  /home/zhoujingyi/proj63-vm-stage1/fast1208/source/include/linux/hung_task.h  (blocker helpers)
4c05f77f758e63713f02395d5f11c59787b3be9d4eb78cfac1d4a56e82dc0866  patches/proj63/ordinary-mutex-typed-slowpath.patch  (reviewed change)
```
