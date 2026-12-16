# Offline paired fairness gate (cloud candidate)

Run the synthetic checks only:

    python3 -B -S -m unittest -v test_offline_progress test_paired_fairness

`assess_pair` accepts an a priori plan and one reference + candidate capture
from distinct boots. It never opens files, starts workloads, or computes
latency percentiles. Result size depends on planned roles, not event count.
`ValueError` (or `TypeError` for a malformed timestamp pair) means a data
quality rejection, not a verdict on the arm.

Freeze the arm names/configuration hashes independently. The arm digest
identifies the actual configuration (e.g. immutable image and runtime flags),
not an arm name or boot nonce. Common **load** identity fixes the input/harness,
work, offered pressure, role policy and priority; common **environment**
identity fixes the host/guest plan, clock policy, acceleration, and affinity.
The caller must verify these hashes and stream-health attestations against
actual sources. Equality alone does not establish provenance or health.

Per role, this contract is closed loop (one outstanding request, no carry-in).
A zero-based request sequence plus **independent** producer totals and
loss/completeness counters are required; totals reconstructed from the same
rows cannot prove completeness. Timestamp domains use `boot_id/clock`, all
events belong to their declared arm, and measurement times must be in
`[start, end)`. If no grant was observed before the cut, record pending, not
an out-of-window grant. Retain later drain/timeout records separately.
Unknown, truncated, or missing streams must not become zero progress.

Reports distinguish no requests, requests but no grants, observed wait
over the cap, and unresolved pending waits. Elapsed time on a pending
request is only a lower bound; exact wait-cap equality is not a violation.
The max completion gap includes both boundary intervals and is not a wait
duration; use it cautiously under nonsaturated demand. A technically
comparable pair with poor fairness is returned, not filtered or replaced.
One pair cannot establish a benchmark-level pass, performance gain or a
statistical guarantee; enforce cohort identity, arm order, unique boots
across blocks, and all pre-registered gates separately.

No measurement interfaces, historical evidence, or product kernel code
were changed. Synthetic tests do not establish actual collection integrity.
