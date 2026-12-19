# SPDX-License-Identifier: MIT
"""Arithmetic and fail-closed cases only. Never part of a performance batch."""
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from stats import Analysis, compare, directions, pair_summary, qualify, spread, out_csv, recorded_sum
from metrics import quantiles
from formal import series
from recount import verify_summary


def record(d):
    return dict(meta=dict(host_cpu_ns=100*d),elapsed_ns=d,G=1,
                cells=dict(wait=dict(**quantiles([d]*7),precise=d>=200)),
                metrics=dict(throughput=1000/d,same_pct=d/10),meter={},actions={})


class TestStats(unittest.TestCase):
    def test_recorded_order(self):
        self.assertEqual(recorded_sum([0.1] * 10 + [0.0, 0.0]), 0.9999999999999999)
        self.assertEqual(recorded_sum([2**60, 1, 1]), 2**60 + 2)

    def test_ranks(self):
        q=quantiles(range(1,1025))
        self.assertEqual((q['p50'],q['p95'],q['p99'],q['maximum']),(512,973,1014,1024))
        self.assertEqual(spread(list(range(1,13)))['iqr'],6)
        self.assertEqual(spread([30])['median'],30)
        self.assertEqual(spread([]),{'n':0})

    def test_precheck(self):
        batch=[record(1000),record(1050)]+[record(200)]*12
        self.assertEqual(list(qualify(batch))[0]['qualified'],1)
        batch[1]=record(1051)
        self.assertEqual(list(qualify(batch))[0]['qualified'],0)
        batch[1]=record(1000)
        batch[-1]=record(199)
        g,=qualify(batch)
        self.assertEqual((g['qualified'],g['stable'],g['failed_ids']),(0,1,'block-12'))
        with self.assertRaises(ValueError):
            list(qualify(batch[:-1]))

    def test_host_restart(self):
        # An incomplete host period cannot grant the original timing qualification.
        from stats import flatten
        table={}
        for arm in ('A','B'):
            for phase,n in (('screen',2),('blocks',12)):
                for block in range(1,n+1):
                    value=1000 if block<10 else 4000
                    r=record(value if arm=='A' else (value//2 if block<10 else value*2))
                    table['x',phase,block,arm]=r,flatten(r)
        study=Analysis()
        spec=dict(arms=['A','B'],pairs=['A/B'])
        for segment in ('initial','resumed'):
            study.one_scene('x',spec,table,segment=segment)
        rows=[r for r in study.pairs if r['metric']=='t.wait.p50']
        self.assertEqual([(r['segment'],r['n'],r['median'],r['qualified']) for r in rows],
                         [('initial',9,50,0),('resumed',3,-100,0)])
        self.assertEqual([g['local_pass'] for g in study.gates],[1,1,0,0])
        self.assertEqual([r['block'] for r in study.changes if r['metric']=='t.wait.p50'
                          and r['segment']=='resumed'],[10,11,12])
        self.assertIsNone(study.gates[-1]['stable'])
        with self.assertRaises(ValueError):
            pair_summary([2]*9,[1]*9,'lower_pct')

    def test_units(self):
        self.assertEqual(compare(5,1,directions('m.M_max_gap')),80)
        self.assertEqual(compare(5,1,directions('m.M_rate')),-80)
        self.assertEqual(compare(0,95,directions('m.same_pct')),95)
        self.assertIsNone(compare(-1,100,'lower_pct'))
        self.assertIsNone(compare(0,0,'higher_pct'))
        self.assertEqual(compare(7,4,directions('a.nest_dsq')),-3)
        data,_=pair_summary([0,20,20,25]*3,[20,18,20,30]*3,'lower_pct')
        self.assertEqual([data[k] for k in ('n','improved','worse','equal','undefined','median')],
                         [9,3,3,3,3,0])

    def test_two_parsers(self):
        analysis=Analysis()
        spec=series('quiet')
        name='numeric-unit'
        table={}
        g={}
        from stats import flatten
        for i,arm in enumerate(spec['arms']):
            g[name,arm]=[]
            for phase,n in [('screen',2),('blocks',12)]:
                for j in range(1,n+1):
                    r=record(1000+i*10+j)
                    table[name,phase,j,arm]=r,flatten(r)
                    g[name,arm].append(r)
        analysis.one_scene(name,spec,table)
        with TemporaryDirectory() as base:
            root=Path(base)
            for s in ('gates','pairs','arms'):
                out_csv(root/(s+'.csv'),getattr(analysis,s))
            verify_summary(root,g,{name:spec['pairs']})
            bad=deepcopy(g)
            bad[name,'K4'][2]['cells']['wait']['precise']=False
            with self.assertRaises(ValueError):
                verify_summary(root,bad,{name:spec['pairs']})


if __name__=='__main__':
    unittest.main()
