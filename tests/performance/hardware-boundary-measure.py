#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure frozen PLATFORM-base/PLATFORM-candidate binaries; no builds.

Optional third argument: context selects longer concurrency-only controls;
boundary selects CPU/native boundary lanes only.
Hardware SVC is a simulated return; hlt includes exact stub authorization.
"""
from pathlib import Path
import subprocess,json,time,os,hashlib,statistics,sys
out=Path(sys.argv[1]);platform=sys.argv[2]
env=dict(os.environ,MVK_CONFIG_LOG_LEVEL='0')
cases=[(x,4096,1,1)for x in ['svc','hlt','metadata']]+[('tape',max(64,8192//b),b,1)for b in [1,16,64,256,1024]]
cases += [(x,max(64,8192//b),b,t)for x in ['context-shared','context-separate','context-devices','context-pools']for t in [1,2,4]for b in [1,64,1024]]
if len(sys.argv)>3 and sys.argv[3]=="context":
 cases=[(m,max(64,262144//b),b,t) for m,n,b,t in cases if m.startswith("context")]
if len(sys.argv)>3 and sys.argv[3]=="boundary":
 cases=[case for case in cases if not case[0].startswith("context")]
if len(sys.argv)>3 and sys.argv[3]=="gpu-boundary":
 cases=[case for case in cases if case[0] in ("metadata", "tape")]
rows=[]
for cycle in range(4):
 for mode,n,b,t in cases:
  for arm in (['base','candidate']if cycle%2==0 else ['candidate','base']):
   transports=['smccc','mmio']if platform=='linux' and not mode.startswith('context')else ['host']
   for transport in transports:
    name=f'{platform}-{cycle}-{arm}-{transport}-{mode}-{b}-{t}';exe=out/(platform+'-'+arm)
    command=[str(exe),mode,str(n),str(b),str(t)]
    if platform=='linux' and transport!='host':command=['taskset','-c','2',*command]
    callenv=dict(env)
    if transport!='host':callenv['TRAMES_KVM_TRANSPORT']=transport
    with(out/(name+'.stdout')).open('w')as f,(out/(name+'.stderr')).open('w')as e:
     result=subprocess.run(command,env=callenv,stdout=f,stderr=e,timeout=90)
    assert result.returncode==0,(name,result.returncode)
    data=[json.loads(line)for line in(out/(name+'.stdout')).read_text().splitlines()]
    assert len(data)==6*t,(name,len(data))
    for r in data:
     assert(r['mode'],r['batch'],r['calls'])==(mode,b,n)
     if not mode.startswith('context'):assert r['checksum']==(42*n if mode=='svc'else 0)
    samples=[max(r['ns']for r in data if r['sample']==i)for i in range(1,6)]
    rows.append(dict(name=name,cycle=cycle,arm=arm,transport=transport,mode=mode,batch=b,threads=t,calls=n,samples_ns=samples,median_ns=statistics.median(samples),command=command))
    (out/(platform+'-measurements.json')).write_text(json.dumps(rows,indent=2)+'\n')
 print(f'{platform} cycle {cycle+1}/4 complete',flush=True)
summary=[]
for mode,n,b,t in cases:
 for transport in (['smccc','mmio']if platform=='linux'and not mode.startswith('context')else['host']):
  times={a:statistics.median(r['median_ns']for r in rows if(r['arm'],r['mode'],r['batch'],r['threads'],r['transport'])==(a,mode,b,t,transport))for a in ['base','candidate']}
  summary.append(dict(mode=mode,batch=b,threads=t,transport=transport,ns_per_call={a:v/n/t for a,v in times.items()},speedup=times['base']/times['candidate']))
(out/(platform+'-summary.json')).write_text(json.dumps(dict(results=summary,sha256={a:hashlib.sha256((out/(platform+'-'+a)).read_bytes()).hexdigest()for a in ['base','candidate']}),indent=2)+'\n')
print(json.dumps(summary,indent=2),flush=True)
