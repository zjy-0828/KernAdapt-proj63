#!/usr/bin/env python3
"""Offline SC model, not kernel execution. Three counted readers, one writer.
Two slots. No new admissions, recursion, memory reordering, signals or scheduler.
V5 reference: KernAdapt-proj63 2b35893, linux-6.18-v5.patch:3439-3525.
"""
from collections import deque
from typing import NamedTuple
import json

FREE, W = -1, 3


class State(NamedTuple):
    # Reader PC and target slot. All readers already hold a physical read.
    pc: tuple
    guard: tuple = (FREE, FREE)
    task: tuple = (FREE, FREE)
    publishes: tuple = (0, 0, 0)
    step: int = -1  # open, then number of COMPLETED guard visits


def put(t, i, v):
    return t[:i] + (v,) + t[i+1:]


def actions(s, mode, visits):
    for i, (pc, k) in enumerate(s.pc):
        def go(new, slot=k, **kwargs):
            return s._replace(pc=put(s.pc, i, (new, slot)), **kwargs)
        r = f'R{i}:'
        if pc == 'pre':
            yield r+'open?' + str(s.step < 0), go('try' if s.step < 0 else 'anon')
        elif pc == 'try':
            if s.guard[k] != FREE or s.task[k] != FREE:
                if k == 0:
                    yield r+'skip0', go('try', 1)
                else:
                    yield r+'slots-busy', go('anon')
            else:
                target = 'publish' if mode == 'V5' else 'check'
                yield r+f'claim{k}', go(target, guard=put(s.guard,k,i))
        elif pc == 'check':
            if s.step >= 0:
                yield r+f'closed-drop{k}', go('anon', guard=put(s.guard,k,FREE))
            elif mode == 'serialized':
                yield r+f'check+publish{k}', go('held', task=put(s.task,k,i),
                                               publishes=put(s.publishes,i,s.publishes[i]+1))
            else:
                yield r+'open', go('publish')
        elif pc == 'publish':
            g = put(s.guard,k,FREE) if mode == 'unguarded' else s.guard
            yield r+f'publish{k}', go('held', guard=g, task=put(s.task,k,i),
                                      publishes=put(s.publishes,i,s.publishes[i]+1))
        elif pc == 'held':
            if mode == 'twice':
                yield r+'publish-again', go('held',publishes=put(s.publishes,i,s.publishes[i]+1))
            if mode == 'unlock-first':
                yield r+f'unlock-before-clear{k}', go('stale',guard=put(s.guard,k,FREE))
            else:
                yield r+f'clear{k}', go('unlock',task=put(s.task,k,FREE))
        elif pc == 'unlock':
            yield r+f'unlock{k}', go('drop',guard=put(s.guard,k,FREE))
        elif pc in ('anon','drop'):
            yield r+'up_read', go('done')
    if s.step < 0:
        yield 'W:close', s._replace(step=0)
    elif s.step < visits:
        k = s.step % 2
        if s.guard[k] == FREE:
            yield f'W:lock{k}', s._replace(guard=put(s.guard,k,W))
        elif s.guard[k] == W:
            yield f'W:unlock{k}', s._replace(guard=put(s.guard,k,FREE),step=s.step+1)
    elif s.step == visits and (mode == 'early-entry' or all(p == 'done' for p,k in s.pc)):
        yield 'W:enter', s._replace(step=visits+1)


def violation(s, visits):
    if max(s.publishes) > 1:
        return 'multiple-publications'
    for k,t in enumerate(s.task):
        if t != FREE:
            if s.guard[k] != t:
                return 'missing-guard'
            if s.step > visits-2+k:
                return 'published-after-final-visit'
    if s.step > visits and any(p != 'done' for p,k in s.pc):
        return 'entered-with-reference'


def run(mode, visits=2, expected=None):
    start = State((('pre' if mode == 'V5' else 'try',0),)*3)
    todo, pred, edges, cover = deque([start]), {start:None}, 0, set()
    while todo:
        s = todo.popleft()
        error = violation(s,visits)
        if error:
            trace = []
            while pred[s] is not None:
                s, event = pred[s]
                trace.append(event)
            if expected != error:
                raise ValueError((mode,error,trace[::-1]))
            return dict(rejected=error, shortest=trace[::-1])
        if 0 <= s.step < visits and s.guard[s.step%2] in (0,1,2):
            cover.add('writer-blocked')
        if s.step == visits and [p for p,k in s.pc if p!='done'] == ['anon']:
            cover.add('anonymous-last')
        if s.step > visits:
            cover.add('entry')
        outgoing = 0
        for label, t in actions(s,mode,visits):
            outgoing += 1
            edges += 1
            if 'publish' in label:
                cover.add('guarded-publish-after-close' if s.step >= 0 else 'publish-open')
            if 'slots-busy' in label:
                cover.add('overflow')
            if 'closed-drop' in label:
                cover.add('closed-drop')
            if t not in pred:
                pred[t] = (s,label)
                todo.append(t)
        if not outgoing and s.step <= visits:
            raise ValueError(('dead end', s))
    required = {'entry','writer-blocked','anonymous-last','publish-open','closed-drop','overflow'}
    if mode != 'serialized':
        required.add('guarded-publish-after-close')
    if expected or required-cover:
        raise ValueError((mode,expected,required-cover))
    return dict(states=len(pred), transitions=edges, reached=sorted(cover))


if __name__ == '__main__':
    results = {'serialized-reference':run('serialized'), 'claim-first':run('single'),
               'claim-first-double':run('double',4)}
    for variant, issue in [('V5','published-after-final-visit'),
                           ('unlock-first','missing-guard'), ('unguarded','missing-guard'),
                           ('twice','multiple-publications'),('early-entry','entered-with-reference')]:
        results[variant] = run(variant, expected=issue)
    print(json.dumps(results,indent=2))
