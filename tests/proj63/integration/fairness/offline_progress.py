"""Offline reference only. No data collection or retrospective gap correction."""

from collections.abc import Iterable, Mapping, Set
from typing import NamedTuple

Stamp = tuple[str, int]


class WindowProgress(NamedTuple):
    count: int
    max_gap_ns: int


def _stamp(value: Stamp) -> Stamp:
    if type(value) is not tuple or len(value) != 2:
        raise TypeError("expected (clock_domain, timestamp_ns)")
    domain, ns = value
    if type(domain) is not str or type(ns) is not int:
        raise TypeError("expected a clock domain and integer nanoseconds")
    if not domain or domain.strip() != domain or ns < 0:
        raise ValueError("invalid clock domain or negative timestamp")
    return domain, ns


def clipped_progress(start: Stamp, end: Stamp, events: Iterable[Stamp]) -> WindowProgress:
    """Count completions and the longest event-free interval in [start, end).

    Each stamp is (capture-specific clock domain, nonnegative integer ns).
    A domain must identify one boot and clock, not just a clock name. Matching
    labels do not prove clock health or trace completeness. Supply the complete
    ordered record for ONE worker; an empty stream means known zero events,
    never missing data. Equal timestamps may represent distinct completions.
    Start counts, end does not. Both window edges bound gaps; no events means
    a full-window gap. Every input is validated, even outside the window.
    """
    domain, left = _stamp(start)
    other, right = _stamp(end)
    if other != domain or right <= left:
        raise ValueError("need a positive window in one clock domain")
    if isinstance(events, (str, bytes, bytearray, Mapping, Set)):
        raise TypeError("expected an ordered stream of timestamp pairs")

    previous = -1
    last = left
    count = longest = 0
    for event in events:
        source, ns = _stamp(event)
        if source != domain or ns < previous:
            raise ValueError("mixed clock domains or nonmonotone timestamps")
        previous = ns
        if left <= ns < right:
            longest = max(longest, ns - last)
            last = ns
            count += 1
    return WindowProgress(count, max(longest, right - last))
