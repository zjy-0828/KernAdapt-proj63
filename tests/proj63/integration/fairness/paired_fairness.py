"""Strict offline quality/progress gate for one matched closed-loop pair.

This is not a decoder or a benchmark driver. Captures require independent
producer totals, sequence numbers and truthful trace-health metadata.
"""
from dataclasses import dataclass
import re

from offline_progress import Stamp, _stamp, clipped_progress


@dataclass(frozen=True)
class ArmSpec:
    name: str
    config_sha256: str


@dataclass(frozen=True)
class Plan:
    block: str
    reference: ArmSpec
    candidate: ArmSpec
    load_sha256: str
    environment_sha256: str
    clock: str
    window_ns: int
    wait_limit_ns: int
    roles: tuple[str, ...]


@dataclass(frozen=True)
class Attempt:
    seq: int
    requested: Stamp
    acquired: Stamp | None  # None means still waiting at the cut, never unknown


@dataclass(frozen=True)
class RoleTrace:
    role: str
    expected_requests: int
    expected_grants: int
    pending_at_close: int
    carry_in: int
    lost: int
    complete: bool
    requests: tuple[Attempt, ...]


@dataclass(frozen=True)
class ArmTrace:
    block: str
    arm: ArmSpec
    load_sha256: str
    environment_sha256: str
    boot_id: str
    clock: str
    continuous_healthy_clock: bool
    start: Stamp
    end: Stamp
    roles: tuple[RoleTrace, ...]


@dataclass(frozen=True)
class RoleSummary:
    role: str
    requests: int
    grants: int
    pending: int
    max_gap_ns: int
    max_completed_wait_ns: int | None
    max_pending_age_ns: int | None
    window_verdict: str  # met, wait_limit, zero_progress, no_requests, pending


@dataclass(frozen=True)
class ArmSummary:
    arm: str
    roles: tuple[RoleSummary, ...]
    window_verdict: str  # met, failed, unresolved


@dataclass(frozen=True)
class PairSummary:
    block: str
    window_ns: int
    reference: ArmSummary
    candidate: ArmSummary


def _require(value, message):
    if not value:
        raise ValueError(message)


def _token(value):
    return type(value) is str and re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", value) is not None


def _digest(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _integer(value, minimum=0):
    return type(value) is int and value >= minimum


def _spec(value):
    return type(value) is ArmSpec and _token(value.name) and _digest(value.config_sha256)


def _check_plan(plan):
    _require(type(plan) is Plan and _token(plan.block) and _token(plan.clock),
             "invalid block or clock")
    _require(_spec(plan.reference) and _spec(plan.candidate), "invalid arm spec")
    _require(plan.reference.name != plan.candidate.name
             and plan.reference.config_sha256 != plan.candidate.config_sha256,
             "arms require disjoint names and configuration digests")
    _require(_digest(plan.load_sha256) and _digest(plan.environment_sha256),
             "expected frozen load and environment digests")
    _require(_integer(plan.window_ns, 1) and _integer(plan.wait_limit_ns, 1)
             and plan.wait_limit_ns <= plan.window_ns,
             "invalid window or wait limit")
    roles = plan.roles
    _require(type(roles) is tuple and bool(roles) and all(_token(role) for role in roles)
             and len(set(roles)) == len(roles), "invalid or duplicate role names")


def _in_window(stamp, clock, left, right):
    domain, ns = _stamp(stamp)
    _require(domain == clock and left <= ns < right, "foreign clock or out-of-window event")
    return ns


def _role_summary(trace, start, end, limit):
    _require(all(_integer(n) for n in (trace.expected_requests, trace.expected_grants,
                                      trace.pending_at_close, trace.carry_in, trace.lost)),
             "invalid trace counters")
    _require(trace.complete is True and trace.lost == 0 and trace.carry_in == 0
             and type(trace.requests) is tuple
             and len(trace.requests) == trace.expected_requests
             and trace.expected_requests == trace.expected_grants + trace.pending_at_close,
             "incomplete trace, outstanding carry-in, or unclosed counters")

    domain, left = start
    _, right = end
    grants, max_wait, pending_age, available = [], None, None, left
    for seq, row in enumerate(trace.requests):
        _require(type(row) is Attempt and _integer(row.seq) and row.seq == seq,
                 "missing, duplicated or reordered request")
        begin = _in_window(row.requested, domain, left, right)
        _require(begin >= available, "overlap or inconsistent closed-loop request timing")
        if row.acquired is None:
            pending_age, available = right - begin, right
        else:
            got = _in_window(row.acquired, domain, left, right)
            _require(got >= begin, "grant precedes request")
            max_wait = max(max_wait if max_wait is not None else 0, got - begin)
            available = got
            grants.append(row.acquired)

    progress = clipped_progress(start, end, grants)
    _require(progress.count == trace.expected_grants
             and len(trace.requests) - progress.count == trace.pending_at_close,
             "trace rows do not reconcile with producer totals")

    if not trace.expected_requests:
        verdict = "no_requests"
    elif not progress.count:
        verdict = "zero_progress"
    elif (max_wait or 0) > limit or (pending_age or 0) > limit:
        verdict = "wait_limit"
    elif trace.pending_at_close:
        verdict = "pending"
    else:
        verdict = "met"
    return RoleSummary(trace.role, trace.expected_requests, progress.count,
                       trace.pending_at_close, progress.max_gap_ns, max_wait,
                       pending_age, verdict)


def _summarize(plan, trace, arm):
    _require(type(trace) is ArmTrace and trace.block == plan.block
             and _spec(trace.arm) and trace.arm == arm, "unexpected arm/configuration or block")
    _require(trace.load_sha256 == plan.load_sha256
             and trace.environment_sha256 == plan.environment_sha256,
             "non-comparable load or environment")
    _require(_token(trace.boot_id) and trace.clock == plan.clock
             and trace.continuous_healthy_clock is True,
             "unexpected or unhealthy clock")
    domain = trace.boot_id + "/" + trace.clock
    src, left = _stamp(trace.start)
    dst, right = _stamp(trace.end)
    _require(src == dst == domain and right - left == plan.window_ns,
             "incorrect clock domain or measured window duration")
    _require(type(trace.roles) is tuple and all(type(r) is RoleTrace for r in trace.roles)
             and tuple(r.role for r in trace.roles) == plan.roles,
             "missing, extra or reordered role streams")
    summaries = tuple(_role_summary(r, trace.start, trace.end, plan.wait_limit_ns)
                      for r in trace.roles)
    states = {r.window_verdict for r in summaries}
    outcome = ("failed" if states & {"zero_progress", "wait_limit"} else
               "unresolved" if states & {"no_requests", "pending"} else "met")
    return ArmSummary(arm.name, summaries, outcome)


def assess_pair(plan: Plan, reference: ArmTrace, candidate: ArmTrace) -> PairSummary:
    """Reject an incomparable pair; otherwise retain both fairness verdicts.

    Window is [start, end), zero carry-in, one outstanding request per role.
    Completed wait and pending age are separate (pending age is a lower bound).
    Max gap is measured over the window, not time spent blocked.
    """
    _check_plan(plan)
    left = _summarize(plan, reference, plan.reference)
    right = _summarize(plan, candidate, plan.candidate)
    _require(reference.boot_id != candidate.boot_id, "arms reused the same boot")
    return PairSummary(plan.block, plan.window_ns, left, right)
