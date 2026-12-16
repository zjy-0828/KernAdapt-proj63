"""Synthetic-only structural tests; no live workload or host dependency."""
from dataclasses import replace
import unittest

from paired_fairness import ArmSpec, Plan, Attempt, RoleTrace, ArmTrace, assess_pair

PLAN = Plan("block1", ArmSpec("off", "a" * 64), ArmSpec("on", "b" * 64),
            "c" * 64, "d" * 64, "mono", 100, 60, ("low", "high"))


def trace(arm=None, boot=None, waits=((0, 10), (30, 70)), origin=100):
    arm = arm or PLAN.reference
    boot = boot or ("bootN" if arm == PLAN.reference else "bootP")
    domain = boot + "/" + PLAN.clock

    def stamp(ns):
        return (domain, origin + ns)

    def role(name, rows):
        requests = tuple(Attempt(i, stamp(start), None if end is None else stamp(end))
                         for i, (start, end) in enumerate(rows))
        pending = sum(end is None for _, end in rows)
        return RoleTrace(name, len(rows), len(rows) - pending, pending, 0, 0, True, requests)

    return ArmTrace(PLAN.block, arm, PLAN.load_sha256, PLAN.environment_sha256,
                    boot, PLAN.clock, True, stamp(0), stamp(100),
                    (role("low", waits), role("high", ((0, 0), (90, 99)))))


class PairedFairnessTest(unittest.TestCase):
    def setUp(self):
        self.ref = trace()
        self.cand = trace(PLAN.candidate, origin=1_000_000)

    def alter_role(self, **updates):
        low, high = self.cand.roles
        return replace(self.cand, roles=(replace(low, **updates), high))

    def test_valid_uses_relative_own_clock_windows(self):
        pair = assess_pair(PLAN, self.ref, self.cand)
        self.assertEqual((pair.reference.window_verdict, pair.candidate.window_verdict),
                         ("met", "met"))
        low, high = pair.candidate.roles
        self.assertEqual((low.requests, low.grants, low.pending, low.max_gap_ns,
                          low.max_completed_wait_ns, low.max_pending_age_ns),
                         (2, 2, 0, 60, 40, None))
        self.assertEqual((high.grants, high.max_gap_ns), (2, 99))

    def test_reject_same_config_swapped_arm_and_same_boot(self):
        for plan in [replace(PLAN, candidate=replace(PLAN.candidate, config_sha256="a" * 64)),
                     replace(PLAN, candidate=replace(PLAN.candidate, name="off"))]:
            with self.assertRaises(ValueError):
                assess_pair(plan, self.ref, self.cand)
        for candidate in [self.ref, replace(self.cand, arm=ArmSpec("on", "f" * 64)),
                          trace(PLAN.candidate, boot=self.ref.boot_id)]:
            with self.assertRaises(ValueError):
                assess_pair(PLAN, self.ref, candidate)

    def test_reject_different_workload_environment_and_clock(self):
        for changes in [dict(load_sha256="e" * 64), dict(environment_sha256="e" * 64),
                        dict(block="block2"), dict(continuous_healthy_clock=False),
                        dict(continuous_healthy_clock=1), dict(clock="different"),
                        dict(start=self.ref.start),
                        dict(end=(self.cand.end[0], self.cand.end[1] + 1))]:
            with self.assertRaises(ValueError):
                assess_pair(PLAN, self.ref, replace(self.cand, **changes))

    def test_reject_missing_role_loss_carry_in_or_mismatched_counters(self):
        bad = [replace(self.cand, roles=self.cand.roles[:1]),
               replace(self.cand, roles=self.cand.roles[::-1])]
        bad += [self.alter_role(**changes) for changes in [
            dict(complete=False), dict(complete=1), dict(lost=1), dict(carry_in=1),
            dict(expected_requests=3), dict(expected_grants=True),
            dict(expected_grants=1, pending_at_close=1),
        ]]
        for cand in bad:
            with self.assertRaises(ValueError):
                assess_pair(PLAN, self.ref, cand)

    def test_reject_missing_sequence_and_wrong_measurement_bounds(self):
        rows = self.cand.roles[0].requests
        domain, start = self.cand.start
        for changes in [dict(seq=2), dict(requested=(domain, start + 100)),
                        dict(requested=(domain, start + 5)),
                        dict(requested=(domain, start - 1)),
                        dict(acquired=(domain, start + 100)),
                        dict(acquired=(domain, start + 29)),
                        dict(acquired=self.ref.roles[0].requests[1].acquired)]:
            cand = self.alter_role(requests=(rows[0], replace(rows[1], **changes)))
            with self.assertRaises(ValueError):
                assess_pair(PLAN, self.ref, cand)
        cand = trace(PLAN.candidate, waits=((0, None), (50, 70)))
        with self.assertRaises(ValueError):
            assess_pair(PLAN, self.ref, cand)

    def test_keep_unserved_censored_and_absent_work_separate(self):
        for waits, status, arm_status, expected_age in [
            ((), "no_requests", "unresolved", None),
            (((10, None),), "zero_progress", "failed", 90),
            (((0, 2), (40, None)), "pending", "unresolved", 60),
            (((0, 2), (39, None)), "wait_limit", "failed", 61),
            (((0, 61),), "wait_limit", "failed", None),
            (((0, 60),), "met", "met", None),
        ]:
            c = assess_pair(PLAN, self.ref, trace(PLAN.candidate, waits=waits)).candidate
            self.assertEqual((c.roles[0].window_verdict, c.window_verdict,
                              c.roles[0].max_pending_age_ns), (status, arm_status, expected_age))
            if not c.roles[0].grants:
                self.assertEqual(c.roles[0].max_gap_ns, PLAN.window_ns)
                self.assertIsNone(c.roles[0].max_completed_wait_ns)

    def test_valid_regression_retained_even_when_baseline_fails_too(self):
        ref = trace(waits=((0, None),))
        cand = trace(PLAN.candidate, waits=((50, None),))
        result = assess_pair(PLAN, ref, cand)
        self.assertEqual((result.reference.window_verdict, result.candidate.window_verdict),
                         ("failed", "failed"))


if __name__ == "__main__":
    unittest.main()
