#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Describe reader event order after the experiment. No timing or selection gates."""
from pathlib import Path
import struct
import sys

from receipt import read, require, sha
from stats import out_csv

SCENES = ('r8-ext', 'r9-ext', 'r8-fifo', 'r9-fifo')
ARMS = 'FOCL'


def analyze(root):
    rows = []
    for key, rec in read(root / 'measurements.json').items():
        scene, phase, name = key.split('/')
        block, pos, arm = name.split('-')
        require(scene in SCENES and root.name == 'formal-' + scene, 'reader scene')
        d = root / key
        logged = read(d / 'result.json')
        require(logged['ok'] and logged['files']['serial.log'] == rec['meta']['serial'] ==
                sha(d / 'serial.log') and logged['files']['readers.bin'] == sha(d / 'readers.bin'),
                'reader identity')
        # readers.c: 24 scalar words, 3 slots of 22, 6 usage records of 3.
        raw = list(struct.iter_unpack('<108Q', (d / 'readers.bin').read_bytes()))
        require(len(raw) == 1280 and all(x[0] == i and x[1] == int(i < 256)
                                        for i, x in enumerate(raw)), 'reader IDs')
        part = raw[256:]
        require(all(x[4] in (0, 1) and x[6] == 2 and x[8] >= max(x[27], x[49])
                    and x[10] == 0 and x[2] <= x[39 + 22*x[4]] <= x[3]
                    and x[12] <= x[17] < x[18] for x in part), 'reader order')
        # h_guard at snapshot (4) is not necessarily the last guard waited on.
        # End of fixed work (27,49) precedes the public release call. pi19/49
        # are per-reader trace hits; they do not count helper service calls.
        r = dict(scene=scene, phase=phase, block=int(block), pos=int(pos), arm=arm,
                 serial=rec['meta']['serial'], n=len(part),
                 primary_R0=sum(x[4] == 0 for x in part),
                 R0_19=sum(x[39] > 0 for x in part), R1_19=sum(x[61] > 0 for x in part),
                 R0_49=sum(x[40] > 0 for x in part), R1_49=sum(x[62] > 0 for x in part),
                 peer_19_after_snapshot=sum(x[39 + 22*(1-x[4])] > x[3] for x in part),
                 R1_after_R0=sum(x[49] > x[27] for x in part),
                 equal_end=sum(x[49] == x[27] for x in part),
                 M1_before_R1_end=sum(x[17] < x[49] for x in part),
                 R1_end_before_W=sum(x[49] < x[8] for x in part))
        # metrics.shared includes R1's helper priority in this aggregate.
        require(r['R0_19'] + r['R1_19'] + r['R1_49'] == rec['metrics']['pi_up'],
                'PI disagreement')
        # Split each background task's maximum completion duration at the
        # first work instruction. With FIFO interference W can be released
        # only after both neighbours have run. Keep each observation separate.
        for label, start in (('M0', 13), ('M1', 17)):
            x = max(part, key=lambda s: s[start+1] - s[12])
            peak = x[start+1] - x[12]
            require(peak == rec['cells'][label+'_finish']['maximum'], 'background maximum')
            r.update({label+'_peak_index': x[0], label+'_peak_ns': peak,
                      label+'_peak_to_start_ns': x[start] - x[12],
                      label+'_peak_after_start_ns': x[start+1] - x[start],
                      label+'_peak_to_request_ns': x[2] - x[12],
                      label+'_peak_wait_ns': x[8] - x[2]})
        rows.append(r)
    expected = {(phase, i+1, a) for phase, n in (('screen', 2), ('blocks', 12))
                for i in range(n) for a in ARMS}
    require(len(rows) == len(expected) and
            {(r['phase'], r['block'], r['arm']) for r in rows} == expected, 'incomplete reader group')
    for arm in ARMS:
        group = [r for r in rows if r['phase'] == 'blocks' and r['arm'] == arm]
        print(group[0]['scene'], arm, {k: sum(r[k] for r in group)
                                      for k in list(group[0])[6:] if '_peak_' not in k})
    return rows


if __name__ == '__main__':
    out, *roots = map(Path, sys.argv[1:])
    require(roots and len({d.name for d in roots}) == len(roots), 'expected distinct reader groups')
    out_csv(out, [r for d in roots for r in analyze(d)],
            ('scene', 'phase', 'block', 'pos', 'arm', 'serial', 'n'))
