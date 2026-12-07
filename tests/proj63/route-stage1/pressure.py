"""Strict extra source checks for a matrix with pressure-bearing LockCoop."""
from audit import check, numeric, one


def check_pressure(text):
    lines = text.splitlines()
    events = [numeric(line) for line in lines if line.startswith('MUTEX_PI ns=')]
    trials = [numeric(line) for line in lines if 'P63ACTION trial=' in line]
    workers = [numeric(line) for line in lines if 'P63WAITER trial=' in line]
    verified = 0
    for trial in trials:
        members = {w['tid']: w for w in workers if w['trial'] == trial['trial']}
        same = [e for e in events if e['owner'] == trial['owner'] and e['lock'] == trial['lock']]
        held = [e for e in same if trial['held'] <= e['ns'] <= trial['work_end']]
        ticks = [e for e in held if e['kind'] == 8 and e['site'] == 4]
        samples = [e for e in held if e['kind'] == 15]
        check(len(ticks) == len(samples) and ticks, 'pressure sample/action count')
        last = trial['held']
        for sample, tick in zip(samples, ticks):
            decision = sample['after']
            stamp = sample['before']
            check(last <= decision <= sample['ns'] <= tick['ns'] and sample['result'] > 0,
                  'positive pressure at this tick')
            source = one([e for e in held if e['kind'] == 14 and e['before'] == stamp],
                         'unique published pressure generation')
            tid = source['waiter']
            check(tid in members, 'source waiter identity')
            wait = one([e for e in same if e['kind'] == 1 and e['waiter'] == tid], 'source wait')
            end = one([e for e in same if e['kind'] == 4 and e['waiter'] == tid], 'source end')
            check(members[tid]['req'] <= wait['ns'] <= stamp <= source['ns'] <= decision and
                  decision - stamp <= 200_000_000 and tick['ns'] < end['ns'] <= members[tid]['acq'],
                  'live source for pressure generation')
            last = tick['ns']
            verified += 1
    return verified
