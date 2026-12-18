#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Make the rejected start and verified fallback independently addressable."""
import json
from pathlib import Path
import sys
from receipt import read, require, check, sha, one


def recovery(root):
    p=root/'rejection'
    rejected=p/'B'
    fallback=p/'confirm'
    a,b,c=[check(d/'boot') for d in [p/'observe',rejected,fallback]]
    receipt=read(rejected/'status.json')
    post=read(rejected/'postflight.json')
    reason=read(rejected/'critic.json')
    rollback=read(p/'assessed.json')
    decision=read(fallback/'decision.json')
    final=read(fallback/'status.json')
    actual=read(fallback/'measurement.json')
    end=read(p/'closed.json')
    require([a['mode'],b['mode'],c['mode']]==['K1','K4','K0'] and
            len({a['serial'],b['serial'],c['serial']})==3,'wrong failure sequence')
    require(receipt['serial']==b['serial'] and receipt['status']=='scheduler_startup_failure'
            and receipt['returncode']==1 and not receipt['attached'] and
            post['verdict']=='block' and 'guest_rejected_or_incomplete' in post['blocking_reasons']
            and not reason['report']['valid'] and
            'scheduler_startup_failure' in reason['failure']['categories'],'expected blocked load')
    trace=(rejected/'boot/serial.log').read_text()
    error=one(r"^libbpf: failed to initialize skeleton BPF object 'scx_lockcoop': -([A-Z]+)$",trace)
    require(error=='EMFILE' and 'KA_REJECT code=1 limit=16 state=disabled seq=0' in trace,
            'unexpected diagnostic failure')
    require(rollback['apply']==decision['guest_profile']==end['op']=='K0'
            and rollback['verdicts']['B']['decision']=='rollback'
            and end['measurement']==sha(fallback/'measurement.json')
            and end['commit']==sha(fallback/'committed.json') and final['serial']==c['serial']
            and final['status']=='completed' and not final['returncode'] and not final['attached']
            and final['final_sched_ext_state']=='disabled' and actual['meta']==c and
            not actual['actions'] and not actual['metrics'].get('jobs') and actual['params']['class']==1
            and not any(actual['meter'].values()) and read(fallback/'postflight.json')['verdict']=='allow',
            'fallback did not restore state')
    log=(fallback/'boot/serial.log').read_text()
    clean=one(r'^KA_POST KA_SANITY .* class=([A-Z]+) rounds=256 bad=0$',log)
    require(clean=='FAIR' and 'KA_CLEAN state=disabled seq=0' in log,'FAIR reset not confirmed')
    return dict(error=error,postflight=post['verdict'],attached=receipt['attached'],
                applied=end['op'],end_state=final['final_sched_ext_state'],fair=clean=='FAIR',
                jobs=actual['metrics'].get('jobs',0),serial=c['serial'],profile_serial=a['serial'],
                rejected_serial=b['serial'],closure=sha(p/'closed.json'))


if __name__=='__main__':
    obj=recovery(Path(sys.argv[1]))
    with Path(sys.argv[2]).open('x') as f:
        json.dump(obj,f,indent=2,sort_keys=True)
        f.write('\n')
    print('Verified',obj['error'],'->',obj['applied'],obj['serial'])
