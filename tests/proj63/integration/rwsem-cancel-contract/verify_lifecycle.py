#!/usr/bin/env python3
"""Validate declared synthetic lock lifecycle events. Not an execution harness."""
import argparse
import errno
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

HEADER = {"schema": "lock-lifecycle.synthetic.v1", "kind": "synthetic"}
ID = re.compile(r"[a-zA-Z0-9_.:-]{1,96}", re.ASCII)
KEY_FIELDS = ("boot", "lock", "writer", "attempt")
BASE_FIELDS = {"episode", "event", *KEY_FIELDS}
EXTRA_FIELDS = {
    "begin": set(),
    "open": {"resource_type", "token"},
    "close": {"resource_type", "token"},
    "cancel_requested": set(),
    "decision": {"result"},
    "return": {"rc"},
    "enter": set(),
    "release": set(),
    "end": set(),
}
RESOURCE_TYPES = ("gate", "guard", "wait", "donation")


class InvalidSequence(ValueError):
    """A declared sequence cannot establish the synthetic contract."""


def unique_object(pairs):
    valid = {}
    for key, value in pairs:
        if key in valid:
            raise InvalidSequence(f"duplicate JSON property {key!r}")
        valid[key] = value
    return valid


def invalid_constant(value):
    raise InvalidSequence(f"invalid JSON constant {value!r}")


def require(condition, message):
    if not condition:
        raise InvalidSequence(message)


def valid_id(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


@dataclass
class Episode:
    key: tuple
    live: set = field(default_factory=set)
    requested: bool = False
    decision: str | None = None
    rc: int | None = None
    entered: bool = False
    released: bool = False
    ended: bool = False


class Ledger:
    def __init__(self):
        self.episodes = {}
        self.identity_names = {}
        self.used_tokens = set()
        self.writers = {}

    def account(self, row):
        require(isinstance(row, dict), "a row must be a JSON object")
        event = row.get("event")
        require(isinstance(event, str) and event in EXTRA_FIELDS,
                "unknown event")
        require(row.keys() == BASE_FIELDS | EXTRA_FIELDS[event],
                "missing or unexpected fields")
        name = row["episode"]
        key = tuple(row[k] for k in KEY_FIELDS)
        require(all(valid_id(x) for x in (name, *key)), "invalid episode identity")
        if event == "begin":
            require(name not in self.episodes, "duplicate episode label")
            require(key not in self.identity_names, "episode identity already bound")
            self.episodes[name] = Episode(key)
            self.identity_names[key] = name
            return

        ep = self.episodes.get(name)
        require(ep is not None, "unknown episode")
        require(ep.key == key, "episode identity mismatch")
        require(not ep.ended, "event after episode end")
        lock_key = key[:2]

        if event in ("open", "close"):
            kind, token = row["resource_type"], row["token"]
            require(kind in RESOURCE_TYPES and valid_id(token),
                    "invalid resource type or token")
            pair = (kind, token)
            if event == "open":
                require(ep.decision is None, "bookkeeping opened after decision")
                require(token not in self.used_tokens, "resource token reused")
                self.used_tokens.add(token)
                ep.live.add(pair)
            else:
                require(pair in ep.live, "resource not owned by this episode")
                ep.live.remove(pair)
        elif event == "cancel_requested":
            require(ep.rc is None and not ep.requested, "late or duplicate cancel request")
            ep.requested = True
        elif event == "decision":
            require(ep.decision is None, "duplicate ownership decision")
            result = row["result"]
            require(result in ("grant", "cancel"), "unknown ownership decision")
            if result == "cancel":
                require(ep.requested, "cancel decision lacks a request")
            else:
                require(lock_key not in self.writers, "overlapping exclusive grants")
                self.writers[lock_key] = name
            ep.decision = result
        elif event == "return":
            require(ep.rc is None, "duplicate API return")
            require(ep.decision is not None, "API return before ownership decision")
            rc = row["rc"]
            expected = 0 if ep.decision == "grant" else -errno.EINTR
            require(type(rc) is int and rc == expected,
                    "API return contradicts the decision")
            require(not any(kind in ("wait", "donation") for kind, _ in ep.live),
                    "API return leaves live wait/donation state")
            require(rc == 0 or not ep.live, "cancel return leaves internal resources")
            ep.rc = rc
        elif event == "enter":
            require(ep.rc == 0 and not ep.entered and not ep.released,
                    "entry without a unique successful return")
            ep.entered = True
        elif event == "release":
            require(ep.rc == 0 and ep.entered and not ep.released
                    and self.writers.get(lock_key) == name,
                    "release without a matching write owner")
            ep.released = True
            del self.writers[lock_key]
        elif event == "end":
            require(ep.rc is not None, "episode end before API return")
            require(not ep.live, "episode end leaves internal resources")
            require(ep.rc != 0 or (ep.entered and ep.released),
                    "successful episode lacks paired entry/release")
            ep.ended = True

    def summarize(self):
        require(bool(self.episodes), "no episodes")
        require(all(ep.ended for ep in self.episodes.values()), "unfinished episodes")
        require(not self.writers, "unreleased write ownership")
        return {
            "kind": "synthetic",
            "episodes": len(self.episodes),
            "grants": sum(ep.rc == 0 for ep in self.episodes.values()),
            "cancels": sum(ep.rc != 0 for ep in self.episodes.values()),
        }


def verify(lines):
    ledger = Ledger()
    has_header = False
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line, object_pairs_hook=unique_object,
                             parse_constant=invalid_constant)
            if not has_header:
                require(row == HEADER, "required synthetic schema header is missing")
                has_header = True
            else:
                ledger.account(row)
        except (InvalidSequence, json.JSONDecodeError) as exc:
            raise InvalidSequence(f"line {number}: {exc}") from None
    require(has_header, "required synthetic schema header is missing")
    return ledger.summarize()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", help="synthetic JSONL file or - for stdin")
    args = parser.parse_args()
    try:
        if args.fixture == "-":
            result = verify(sys.stdin)
        else:
            with Path(args.fixture).open(encoding="utf-8") as stream:
                result = verify(stream)
    except (OSError, UnicodeError, InvalidSequence, RecursionError) as exc:
        print(f"SYNTHETIC REJECT: {exc}", file=sys.stderr)
        return 1
    print("SYNTHETIC PASS:", json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
