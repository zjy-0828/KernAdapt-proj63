#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AI-assisted independent bounded reader check. Python 3.10+. No kernel actions."""
from collections import deque
import json

# Reader stages: prefilter, try, check, publish, held, cleared,
# drop-reference, done, anonymous. Keep slot after exit as the source model does.
PRE, TRY, CHECK, PUBLISH, HELD, CLEARED, DROP, DONE, ANON = range(9)


def walk(order, check=True):
    # (reader stage, target slot, lifetime publications), writer cursor.
    # -1 gate open, 2*k before visit k, 2*k+1 holding guard, 2*N scan ended.
    first = (((PRE, 0, 0),)*3, -1)
    pending = deque([(first, ())])
    seen = {first}
    limit, edges, terminal = 2*len(order), 0, 0
    while pending:
        (readers, w), path = pending.popleft()
        owners = [-1, -1]
        if 0 < w < limit and w % 2:
            owners[order[w//2]] = 3
        references = sum(p != DONE for p, _, _ in readers)
        if w > limit and references:
            raise ValueError(("early entry", path))
        for i, (p, s, count) in enumerate(readers):
            if count > 1:
                raise ValueError(("duplicate", path))
            if CHECK <= p <= CLEARED:
                if owners[s] != -1:
                    raise ValueError(("owner", path))
                owners[s] = i
            if p == HELD and w >= 0 and s not in order[w//2:]:
                if check:
                    raise ValueError(("late", path))
                return dict(late=path)
        moves = []
        for i, (p, s, count) in enumerate(readers):
            def move(new, slot=s):
                item = (new, slot, count + (new == HELD))
                moves.append((f"R{i}:{new}@{slot}", (readers[:i]+(item,)+readers[i+1:], w)))
            if p == PRE:
                move(TRY if w < 0 else ANON)
            elif p == TRY:
                if owners[s] == -1:
                    move(CHECK if check else PUBLISH)
                elif s == 0:
                    move(TRY, 1)
                else:
                    move(ANON)
            elif p == CHECK:
                move(PUBLISH if w < 0 else ANON)
            elif p in (PUBLISH, HELD, CLEARED):
                move(p+1)
            elif p in (ANON, DROP):
                move(DONE)
        if w <= limit:
            if not references and (w == -1 or w % 2 == 0):
                moves.append(("W:enter", (readers, limit+1)))
            elif w < limit and (w % 2 or owners[order[w//2]] == -1):
                moves.append((f"W:{w+1}", (readers, w+1)))
        if not moves:
            if references or w != limit+1 or owners != [-1, -1]:
                raise ValueError(("residue", path))
            terminal += 1
        edges += len(moves)
        for name, nxt in moves:
            if nxt not in seen:
                pending.append((nxt, path+(name,)))
                seen.add(nxt)
    if not check or not terminal:
        raise ValueError("missing counterexample or completion")
    return dict(states=len(seen), transitions=edges, terminals=terminal)


out = {s: {"F": walk(tuple(map(int, s)), False),
           "candidate": walk(tuple(map(int, s)))} for s in ("01", "10", "0101")}
if out["01"]["candidate"]["states"] != 14305 or out["01"]["candidate"]["transitions"] != 39742:
    raise ValueError("count mismatch")
print(json.dumps(out, indent=2))

