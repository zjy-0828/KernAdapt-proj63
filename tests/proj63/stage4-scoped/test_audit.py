# SPDX-License-Identifier: MIT
"""Offline parser tests using synthetic records, not measured kernel events."""
import unittest
from audit import BRIDGE_KEYS, STORM_ROUNDS, read, validate_bridge, validate_storm


def bridge_lines():
    return ['BRIDGE %d %d %d %d %d %d %d 0 10' %
            (j,m,r,start,goal,int(start!=goal),goal)
            for j,m,r,start,goal in BRIDGE_KEYS] + ['BRIDGE PASS','GUEST_DONE']


def storm_lines():
    # Independent representation of the declared unsigned seed protocol.
    # These counts are synthetic parser inputs, not recorded writebacks.
    state=630324
    rows=[]
    modulus=2**32
    for i in range(1,STORM_ROUNDS+1):
        state=(state^(state*8192))%modulus
        state=state^(state//131072)
        state=(state^(state*32))%modulus
        first=state%3
        second=(first+1+(state//256)%2)%3
        keep=3-first-second
        rows.append(f'STORM {i} {first} {second} {keep} {int(keep!=2)} 0')
    return rows+[f'STORM END rounds={STORM_ROUNDS} dips=0','GUEST_DONE']


def text(lines):
    return '\n'.join(lines)+'\n'


class AuditTests(unittest.TestCase):
    def test_complete_synthetic_bridge(self):
        rows=validate_bridge(text(bridge_lines()),'G4',0)
        self.assertEqual(len(rows),5)
        self.assertTrue(all(r[3]==512 and r[4]==0 for r in rows))

    def test_bridge_missing_duplicate_and_order(self):
        base=bridge_lines()
        for lines in (base[1:], [base[0]]+base, base[:2][::-1]+base[2:],
                      base[:-2]+['GUEST_DONE','BRIDGE PASS']):
            with self.subTest(length=len(lines)):
                with self.assertRaises(ValueError):
                    validate_bridge(text(lines),'G4',0)

    def test_bridge_bad_fields_and_inconsistent_window(self):
        for replacement in ('BRIDGE 0 0 0 49 49 -1 49 0 10',
                            'BRIDGE 0 0 0 49 49 17 49 0 10',
                            'BRIDGE 0 0 0 49 49 0 49 0 11'):
            lines=bridge_lines()
            lines[0]=replacement
            with self.subTest(replacement=replacement):
                with self.assertRaises(ValueError):
                    validate_bridge(text(lines),'G4',0)

    def test_complete_synthetic_storm(self):
        base=storm_lines()
        self.assertEqual(validate_storm(text(base),'G4'),(STORM_ROUNDS,0))
        self.assertEqual(len({tuple(row.split()[2:5]) for row in base[:-2]}),6)

    def test_storm_missing_duplicate_bad_fields_and_summary(self):
        base=storm_lines()
        for lines in (base[1:], [base[0]]+base,
                      ['STORM 1 0 0 2 1 0']+base[1:],
                      ['STORM 1 0 1 2 0 1']+base[1:],
                      base[:-2]+['STORM END rounds=12000 dips=1','GUEST_DONE']):
            with self.subTest(length=len(lines),first=lines[0],end=lines[-2]):
                with self.assertRaises(ValueError):
                    validate_storm(text(lines),'G4')

    def test_storm_plan_and_transition_witness(self):
        base=storm_lines()
        wrong=base.copy()
        fields=wrong[0].split()
        fields[2],fields[3]=fields[3],fields[2]
        wrong[0]=' '.join(fields)
        with self.assertRaises(ValueError):
            validate_storm(text(wrong),'G4')
        index=next(i for i,z in enumerate(base[:-2]) if z.split()[4]!='2')
        fields=base[index].split()
        fields[-2]='0'
        base[index]=' '.join(fields)
        with self.assertRaises(ValueError):
            validate_storm(text(base),'G4')

    def test_shared_reader_api(self):
        class SyntheticLog:
            def __init__(self, body):
                self.body=body
            def read_text(self, errors):
                return self.body
        self.assertEqual(read(SyntheticLog('GUEST_DONE\n')), 'GUEST_DONE\n')
        with self.assertRaises(ValueError):
            read(SyntheticLog('prefix GUEST_DONE suffix\n'))

    def test_candidate_bridge_gate(self):
        lines=bridge_lines()
        lines[0]='BRIDGE 0 0 0 49 49 2 50 1 10'
        with self.assertRaises(ValueError):
            validate_bridge(text(lines),'G4',0)

    def test_candidate_gate_and_legacy_summary(self):
        base=storm_lines()
        fields=base[0].split()
        fields[-2:]=['1','1']
        base[0]=' '.join(fields)
        base[-2]=f'STORM END rounds={STORM_ROUNDS} dips=1'
        self.assertEqual(validate_storm(text(base),'G2'),(STORM_ROUNDS,1))
        with self.assertRaises(ValueError):
            validate_storm(text(base),'G4')

    def test_terminal_and_warning_gates_for_both(self):
        for base,validate in (
                (bridge_lines(),lambda s:validate_bridge(s,'G4',0)),
                (storm_lines(),lambda s:validate_storm(s,'G4'))):
            for lines in (base[:-1],base+['GUEST_DONE'],base+['WARNING: synthetic'],
                          base[:-1]+['prefix GUEST_DONE suffix']):
                with self.subTest(length=len(lines),last=lines[-1]):
                    with self.assertRaises(ValueError):
                        validate(text(lines))


if __name__=='__main__':
    unittest.main()
