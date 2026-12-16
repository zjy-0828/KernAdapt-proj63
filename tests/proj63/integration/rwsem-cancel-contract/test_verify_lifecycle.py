import errno
import json
from pathlib import Path
import subprocess
import sys
import unittest

from verify_lifecycle import HEADER, InvalidSequence, verify


def row(event, label="a", **fields):
    return {"episode": label, "boot": "synthetic-boot", "lock": "lock-A",
            "writer": "writer-" + label, "attempt": "first", "event": event, **fields}


def grant(label="a"):
    return [row(event, label, **extra) for event, extra in (
        ("begin", {}), ("decision", {"result": "grant"}), ("return", {"rc": 0}),
        ("enter", {}), ("release", {}), ("end", {}))]


def cancel(label="b"):
    return [row(event, label, **extra) for event, extra in (
        ("begin", {}), ("cancel_requested", {}),
        ("decision", {"result": "cancel"}), ("return", {"rc": -errno.EINTR}),
        ("end", {}))]


def resource(event, kind, token, label="a"):
    return row(event, label, resource_type=kind, token=token)


def payload(rows, header=HEADER):
    return [json.dumps(item) for item in (header, *rows)]


class SyntheticLifecycleTest(unittest.TestCase):
    def reject(self, rows, message):
        with self.assertRaisesRegex(InvalidSequence, message):
            verify(payload(rows))

    def test_interleaved_episodes_leave_other_resources_untouched(self):
        a, b = grant(), cancel()
        rows = [a[0], b[0], resource("open", "gate", "gate-a"),
                resource("open", "wait", "wait-b", "b"), b[1], a[1], b[2],
                resource("close", "wait", "wait-b", "b"), b[3], a[2], a[3],
                b[4], a[4], resource("close", "gate", "gate-a"), a[5]]
        self.assertEqual(verify(payload(rows)), {
            "kind": "synthetic", "episodes": 2, "grants": 1, "cancels": 1})

    def test_cancel_request_does_not_rewrite_grant(self):
        rows = grant()
        rows.insert(2, row("cancel_requested"))
        self.assertEqual(verify(payload(rows))["grants"], 1)

    def test_wrong_or_unknown_episode(self):
        for key in ("boot", "lock", "writer", "attempt"):
            with self.subTest(key=key):
                rows = grant()
                rows[2][key] = "other"
                self.reject(rows, "identity mismatch")
        rows = grant()
        rows[2]["episode"] = "other"
        self.reject(rows, "unknown episode")

    def test_same_identity_cannot_start_under_different_label(self):
        base = row("begin")
        self.reject([base, dict(base, episode="alias")], "identity already bound")

    def test_return_cannot_precede_interface_grant(self):
        a = grant()
        self.reject([a[0], resource("open", "gate", "gate-1"), a[2]], "before ownership")

    def test_cancel_cannot_be_reported_as_success(self):
        b = cancel()
        self.reject([*b[:3], row("return", "b", rc=0)], "contradicts")
        self.reject([*b[:4], row("enter", "b")], "entry without")
        self.reject([*b[:4], row("release", "b")], "release without")

    def test_false_return_is_not_integer_zero(self):
        a = grant()
        self.reject([*a[:2], row("return", rc=False)], "contradicts")

    def test_return_rejects_missing_cleanup(self):
        b = cancel()
        for kind in ("wait", "donation", "gate", "guard"):
            with self.subTest(kind=kind):
                self.reject([b[0], resource("open", kind, "pending-b", "b"), *b[1:]],
                            "leaves")

    def test_success_can_carry_gate_but_must_close_it_before_end(self):
        a = grant()
        self.reject([a[0], resource("open", "gate", "pending-a"), *a[1:]],
                    "end leaves internal resources")
        self.reject([a[0], resource("open", "donation", "pending-a"), *a[1:]],
                    "return leaves live wait/donation")

    def test_cross_episode_cleanup_is_rejected(self):
        a, b = grant(), cancel()
        self.reject([a[0], b[0], resource("open", "wait", "wait-b", "b"),
                     resource("close", "wait", "wait-b", "a")], "not owned")

    def test_retired_token_cannot_be_reused(self):
        a, b = grant(), cancel()
        self.reject([a[0], b[0], resource("open", "wait", "one"),
                     resource("close", "wait", "one"),
                     resource("open", "wait", "one", "b")], "token reused")

    def test_cancel_decision_requires_request(self):
        b = cancel()
        self.reject([b[0], *b[2:]], "lacks a request")

    def test_duplicate_decision_or_release(self):
        a = grant()
        self.reject([*a[:2], a[1]], "duplicate ownership decision")
        self.reject([*a[:5], a[4]], "release without")

    def test_overlapping_exclusive_grants_are_rejected(self):
        a, b = grant(), grant("b")
        self.reject([*a[:2], *b[:2]], "overlapping exclusive grants")

    def test_missing_end_or_release_is_not_success(self):
        a = grant()
        self.reject(a[:-1], "unfinished episodes")
        self.reject([*a[:4], a[-1]], "lacks paired entry/release")
        self.reject([], "no episodes")

    def test_schema_and_json_fail_closed(self):
        with self.assertRaisesRegex(InvalidSequence, "synthetic schema header"):
            verify(payload(grant(), {"schema": HEADER["schema"], "kind": "runtime"}))
        with self.assertRaisesRegex(InvalidSequence, "duplicate JSON property"):
            verify([json.dumps(HEADER), '{"episode":"a","episode":"b"}'])
        with self.assertRaisesRegex(InvalidSequence, "invalid JSON constant"):
            verify([json.dumps(HEADER), '{"rc":NaN}'])
        self.reject([dict(row("begin"), now=0)], "unexpected fields")

    def test_cli_status_and_scope_label(self):
        script = Path(__file__).with_name("verify_lifecycle.py")
        for rows, status, label in ((grant(), 0, "SYNTHETIC PASS"),
                                    (grant()[:2], 1, "SYNTHETIC REJECT")):
            with self.subTest(status=status):
                result = subprocess.run([sys.executable, "-B", str(script), "-"],
                                        input="\n".join(payload(rows)), text=True,
                                        capture_output=True, check=False)
                self.assertEqual(result.returncode, status)
                self.assertIn(label, result.stdout if not status else result.stderr)
                if status:
                    self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
