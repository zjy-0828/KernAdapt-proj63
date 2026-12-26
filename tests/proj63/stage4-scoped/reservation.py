#!/usr/bin/env python3
"""Independent verification of a complete reservation coexistence receipt."""
import re

LAYOUT = re.compile(r"RESERVATION_LAYOUT trial=(\d+) q_own=(\d+) separate=(\d+) ready=(\d+)")
STATE = re.compile(
    r"RESERVATION trial=(\d+) step=(\d+) "
    r"q_a=(-?\d+) q_b=(-?\d+) q_held=(\d+) q_recent=(\d+) "
    r"g_a=(-?\d+) g_b=(-?\d+) g_held=(\d+) g_recent=(\d+)"
)
CANCEL = re.compile(r"RESERVATION_CANCEL trial=(\d+) target=(\d+) rc=(-?\d+)")
PASS = re.compile(r"RESERVATION PASS trials=(\d+)")
MARKER = re.compile(r"\bRESERVATION(?:_LAYOUT|_CANCEL)?\b.*$")


def require(condition, explanation):
    if not condition:
        raise ValueError(explanation)


def checked_state(values):
    a, b, held, recent = values
    require(a >= 0 and b >= 0, "negative reservation deadline")
    mask = (1 if a else 0) | (2 if b else 0)
    require(held in (0, 1, 2) and held == mask,
            "held slot/deadline mismatch")
    require(0 <= recent < 2**64, "invalid recent-demand hint")
    return values


def verify_reservation(text):
    """Validate exact trial order, actual withdrawal, and untouched peer state."""
    events = []
    for line in text.splitlines():
        hit = MARKER.search(line)
        if not hit:
            continue
        marker = hit.group()
        for tag, pattern in (("layout", LAYOUT), ("state", STATE),
                             ("cancel", CANCEL), ("pass", PASS)):
            match = pattern.fullmatch(marker)
            if match:
                events.append((tag, tuple(map(int, match.groups()))))
                break
        else:
            raise ValueError("malformed reservation marker: " + marker)
    expected = ["layout", "state", "state", "state", "cancel",
                "state", "state", "state", "state", "state"]
    require([tag for tag, _ in events] == expected * 2 + ["pass"],
            "missing, extra, or out-of-order reservation receipts")
    require(events[-1][1] == (2,), "invalid reservation trial total")

    for first in (0, 1):
        peer = first ^ 1
        run = events[first * len(expected):(first + 1) * len(expected)]
        require(run[0][1] == (first, 1, 1, 1),
                "wrong trial or Q/GROUP object identity")
        require(run[4][1] == (first, peer, -4),
                "signal-aware cancellation did not return -EINTR")
        snapshots = []
        for step, (_, values) in enumerate(x for x in run if x[0] == "state"):
            require(values[:2] == (first, step), "wrong trial/step identity")
            snapshots.append((checked_state(values[2:6]),
                              checked_state(values[6:10])))
        s = snapshots
        expected_masks = [(0, 0), (1, 0), (1, 0), (1, 0),
                          (1, 1), (0, 1), (0, 0), (0, 0)]
        for step, (a, b) in enumerate(expected_masks):
            require(bool(s[step][first][2]) == bool(a) and
                    bool(s[step][peer][2]) == bool(b),
                    f"trial {first} step {step}: unexpected reservation state")
        require(s[1][peer] == s[0][peer], "first entry touched peer")
        require(s[1] == s[2] == s[3], "killable wait or cancel touched reservation")
        require(s[4][first] == s[3][first], "peer entry touched first slot")
        require(s[5][peer] == s[4][peer] and
                s[5][first][3] == s[4][first][3],
                "first successful acquisition changed peer or own hint")
        require(s[6][first] == s[5][first] and
                s[6][peer][3] == s[5][peer][3],
                "peer successful acquisition changed first or own hint")
        require(s[7] == s[6], "post-release reuse changed reservation state")

    return "reservation PASS: 2 mirrored trials, 16 snapshots, 2 cancellations"
