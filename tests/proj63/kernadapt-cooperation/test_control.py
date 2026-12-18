#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline checks with real pilot/qualification logs only. No guest boot."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
import shutil
import inspect
import verify_decisions as audit
from control_stats import flags
from control import (ka,job,write,passive,read,extract,sha,transition,check,
                     receipt_status,REJECTION,batches,SETUPS,STRATEGY)


class Policy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pilots=read(root/'summary.json')
        cls.training=ka.calibrate(cls.pilots)
        cls.batch={}
        for name,settings in read(root/'plan.json').items():
            if settings['mode']!='K1':
                continue
            r=extract(root/name,settings)
            cls.batch[name]=passive(root/name,r,sha(qa/'summary.json'))

    def test_second_policy_reader(self):
        allowed=audit.approval(self.training,self.pilots)
        for key,(_,p) in self.batch.items():
            values=p['signals']
            audit.observed(root/key,self.pilots[key],values)
            self.assertEqual(audit.candidate(values,allowed),ka.select(values,self.training['support'])[0])
        altered=deepcopy(self.training)
        altered['support']['K2']=not altered['support']['K2']
        with self.assertRaises(ValueError):
            audit.approval(altered,self.pilots)
        for key,metric in [('r8-ext-O','eligible_fraction'),('chain-K1','owner_cpu_ms'),
                           ('periodic-K1','background_jobs')]:
            s=self.batch[key][1]['signals']
            with self.assertRaises(ValueError):
                audit.observed(root/key,self.pilots[key],dict(s,**{metric:s[metric]+1}))

    def test_profile_contract(self):
        self.assertEqual(list(inspect.signature(ka.select).parameters),['signals','support'])
        self.assertEqual(len(self.batch),8)
        for ledger,profile in self.batch.values():
            s=profile['signals']
            self.assertEqual(set(s),ka.SIGNALS)
            self.assertTrue(all(type(v) in (float,int) for v in s.values()))
            self.assertEqual(ka.select(s,dict.fromkeys(self.training['support'],False))[0],'K0')
            with self.assertRaises(ValueError):
                ka.select(dict(s,best_result=33),self.training['support'])
            with self.assertRaises(ValueError):
                ka.select(dict(s,scene=1),self.training['support'])
            with self.assertRaises(ValueError):
                ka.select(dict(s,blocked_hz=float('nan')),self.training['support'])
            with self.assertRaises(ValueError):
                ka.select(dict(s,rt_fraction=1.1),self.training['support'])

    def gate(self,instance,choice,ledger,profile,settings,**kwargs):
        return ka.preflight(ledger,profile,choice,instance,training=self.training,
           expected_job=settings,protocol=sha(root/'plan.json'),
           **dict({'authenticated':True,'idle':True},**kwargs))

    def test_arms_and_mutations(self):
        for tag,(ledger,profile) in self.batch.items():
            for strategy in STRATEGY.values():
                choice=ka.decision(profile,self.training,strategy)
                op=choice['guest_profile']
                name='long-read' if tag.startswith('r') else 'clients' if tag.startswith('p') else 'residual'
                settings=job(name,op)
                instance=ka.manifest(ledger,profile,choice,settings,sha(root/'plan.json'))
                result=self.gate(instance,choice,ledger,profile,settings)
                self.assertEqual(result['verdict'],'allow',result['blocking_reasons'])
                args=(instance,choice,ledger,profile,settings)
                for flags in ({'authenticated':False},{'idle':False}):
                    self.assertEqual(self.gate(*args,**flags)['verdict'],'block')
                altered=deepcopy(instance)
                altered['job']['params'].append('ka.fault=1')
                self.assertEqual(self.gate(altered,*args[1:])['verdict'],'block')
                leaked=deepcopy(profile)
                leaked['data_provenance']['contains_oracle_best']=True
                self.assertIn('profile_contains_oracle_best',self.gate(instance,choice,ledger,leaked,
                                                                      settings)['blocking_reasons'])
                with TemporaryDirectory() as tmp:
                    out=Path(tmp)
                    ka.scx_executor.write_manifest(out,altered)
                    write(out/'preflight.json',result)
                    with self.assertRaises(ValueError):
                        ka.scx_executor.execute_lock_guest(out,instance,result,
                                                          lambda *args,**kw:self.fail('unsafe execution'))

    def test_guest_scope(self):
        s=self.batch['r8-ext-O'][1]['signals']
        for wrong in ('K2','K3','K4'):
            self.assertFalse(ka.check_job(job('long-read',wrong),wrong,s,False))
        self.assertFalse(ka.check_job(job('long-read','L'),'L',{**s,'reserved_cpus':0},False))
        mixed=job('long-read','L')
        mixed['mode']='K2'
        self.assertFalse(ka.check_job(mixed,'C',s,False))
        self.assertFalse(ka.check_job(REJECTION,'K4',s,False))
        self.assertEqual(ka.postflight({'returncode':0,'final_sched_ext_state':'enabled'},True,
                                      integrity=True,clean=False)['verdict'],'block')

    def test_critic_real_receipts(self):
        for src,reject in ((root/'chain-K4',False),(qa/'reject',True),(root/'chain-K0',False)):
            with TemporaryDirectory() as tmp:
                out=Path(tmp)
                shutil.copytree(src,out/'boot')
                m=check(out/'boot')
                ledger,profile=self.batch['chain-K1']
                strategy='off' if m['mode']=='K0' else 'always'
                decision=ka.decision(profile,self.training,strategy)
                settings=read(qa/'plan.json')['reject'] if reject else read(root/'plan.json')[src.name]
                app=ka.manifest(ledger,profile,decision,settings,sha(root/'plan.json'))
                pre=self.gate(app,decision,ledger,profile,settings,allow_rejection=reject)
                self.assertEqual(pre['verdict'],'allow',pre['blocking_reasons'])
                status,post=receipt_status(out,m,reject)
                for name,value in [('profile',profile),('decision',decision),('ledger',ledger),
                        ('manifest',app),('preflight',pre),('postflight',post),('status',status)]:
                    write(out/(name+'.json'),value)
                result=ka.review(out)
                self.assertEqual(result['report']['valid'],not reject)
                g=ka.graph(out,result)
                self.assertTrue(all(n['id'] for n in g['nodes']))
                self.assertTrue(any(x['from']=='decision.scheduler' and x['to']=='guard.preflight'
                                  for x in g['edges']))
                self.assertNotIn(str(out),str(g))
                write(out/'ledger.json',{})
                self.assertIn('lock_guest_receipt_invalid',ka.review(out)['report']['invalid_reasons'])

    def test_positions(self):
        seq=list(batches(list(SETUPS)))
        self.assertEqual(len(seq),98)
        for name in SETUPS:
            orders=[c['order'] for c in seq if c['phase']=='blocks' and c['name']==name]
            self.assertEqual(len(orders),12)
            self.assertEqual(len(set(orders)),6)
            self.assertTrue(all(orders.count(x)==2 for x in orders))

    def test_default_comparison(self):
        # Exercise the reporting convention on two real default boots with
        # different inputs. This is a parser test, never a treatment comparison.
        left,right=(self.pilots[k] for k in ('quiet-K0','chain-K0'))
        v=transition(left,right,'K0')
        z=flags(v)
        self.assertEqual(v['decision'],'default')
        self.assertFalse(v['regression'])
        self.assertEqual(z['natural_exceeds'],1)
        self.assertEqual(z['threshold_exceeded'],1)
        self.assertIn('wait_p50_regression',z['default_variation'])
        self.assertEqual(flags(transition(left,left,'K0'))['threshold_exceeded'],0)

    def test_effect_preserves_cost(self):
        for left,right,op in (('chain-K0','chain-K2','K2'),('quiet-K0','quiet-K3','K3'),
                ('periodic-K0','periodic-K4','K4'),('r9-fifo-F','r9-fifo-L','L'),
                ('r8-ext-F','r8-ext-C','C')):
            v=transition(self.pilots[left],self.pilots[right],op)
            self.assertEqual(flags(v)['threshold_exceeded'],int(v['regression']))
            self.assertEqual(flags(v)['natural_exceeds'],0)
            second=audit.outcome(self.pilots[left],self.pilots[right],op)
            self.assertEqual(second,(v['decision'],v['next'],sorted(v['reasons']),[]))
            self.assertEqual(v['next'],'K0' if v['reasons'] else op)
            self.assertEqual(v['decision']=='rollback',bool(v['reasons']))
            if 'M_finish' in v['effects'] and v['effects']['M_finish'] < -25:
                self.assertIn('M_finish_regression',v['reasons'])


if __name__=='__main__':
    root,qa=map(Path,sys.argv[1:3])
    unittest.main(argv=[sys.argv[0]])
