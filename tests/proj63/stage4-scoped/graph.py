# SPDX-License-Identifier: MIT
"""Reconstruct the directed wait graph and check all nodes to a fixed point."""
import sys
from pathlib import Path
from itertools import permutations
def expect(p,n,merge,step):
    types=list(permutations('MGT'))[p]
    edges=[(i,i+1) for i in range(n-1)]
    if merge:
        edges=[(0,2),(1,3),(2,4 if types[1]=='M' else 3),(3,4)]
    adj={i:[] for i in range(n+2)}
    for a,b in edges:
        adj[a].append(b)
    values=[120]*n+[39 if step==3 else 49,49]
    if step in (1,2,3):
        adj[n].append(0)
    if step in (2,3,4):
        adj[n+1].append(1 if merge else 0)
    for _ in range(len(adj)):
        old=values[:]
        for src in adj:
            for dst in adj[src]:
                values[dst]=min(values[dst],old[src])
        if values==old:
            return values[:n]
    raise RuntimeError('no fixed point')
def verify(path):
    text=path.read_text(errors='replace')
    rows=[list(map(int,x.split()[1:])) for x in text.splitlines() if x.startswith('GRAPH ') and x!='GRAPH PASS']
    targets=[[p,n,m,s]+expect(p,n,m,s) for p in range(6)
             for n,m in [(1,0),(2,0),(4,0),(8,0),(16,0),(3,0),(5,1)] for s in range(6)]
    for a,b in zip(rows,targets):
        if a!=b: raise ValueError((path,a,b))
    if len(rows)!=len(targets) or 'GRAPH PASS' not in text or 'GUEST_DONE' not in text:
        raise ValueError(path)
    print(path.name, len(rows), 'snapshots',sum(len(x)-4 for x in rows),'node checks PASS')
if __name__=='__main__':
    for f in sys.argv[1:]: verify(Path(f))
