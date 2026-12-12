# SPDX-License-Identifier: GPL-3.0-or-later
"""Bind original long-running harnesses, or explicitly reuse their sealed receipts.

This module never invents tests or treats a harness exit code as a test oracle.
An operator binding supplies the exact inventory and installed product identity.
"""
import base64
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import time


KINDS={'standards.gvisor':'gvisor','standards.ltp':'ltp','standards.libc':'libc-test',
       'standards.glibc':'glibc','standards.wayland':'wayland','standards.vulkan-cts':'vulkan-cts'}
REVISIONS={'ltp':'d2550ffbbcfe163212cd7e9c132db65ae0fa06ed',
           'libc-test':'63e36e934e8f2bedf645303a90b64098e2af6c8f',
           'glibc':'d2097651cc57834dbfcaa102ddfacae0d86cfb66'}
STATUSES={'passed','failed','skipped','build_failed','no_result','timeout','timed_out',
          'not_applicable_guest_abi','expected_failure','unexpected_pass','quality_warning','compatibility_warning','broken','warning'}


def normalize(kind,raw,inventory):
    """An exact original inventory is required, including entries that did not run."""
    expected=[tuple(x) for x in inventory]
    if not expected or len(set(expected))!=len(expected):raise ValueError('empty or duplicate original inventory')
    data=json.loads(raw) if kind!='wayland' else [json.loads(line) for line in raw.decode('utf-8-sig').splitlines() if line.strip()]
    if kind in REVISIONS and data.get('revision')!=REVISIONS[kind]:raise ValueError('wrong original suite revision')
    rows=data if isinstance(data,list) else data['cases']
    normalized=[]
    for row in rows:
        key=(row['suite'],row['case']) if kind=='gvisor' else (row['name'],) if kind=='wayland' else (row['device'],row['case']) if kind=='vulkan-cts' and 'device' in row else (row['case'],)
        status={'OK':'passed','SKIP':'skipped','FAIL':'failed','TIMEOUT':'timeout','ERROR':'failed'}.get(row.get('result')) if kind=='wayland' else row['status']
        if kind=='ltp' and row.get('exit_code',-1)>=0:
            code=row['exit_code']
            status='passed' if code==0 else next((name for bit,name in [(1,'failed'),(2,'broken'),(4,'warning'),(32,'skipped')] if code&bit),'failed')
        if kind=='vulkan-cts':
            status={'Pass':'passed','NotSupported':'skipped','Fail':'failed','ResourceError':'failed',
                    'InternalError':'failed','Crash':'failed','Timeout':'timeout','QualityWarning':'quality_warning',
                    'CompatibilityWarning':'compatibility_warning'}.get(status,status)
        if status not in STATUSES:raise ValueError('unknown original test outcome: '+str(status))
        normalized.append(dict(key=list(key),status=status))
    keys=[tuple(r['key']) for r in normalized]
    if len(set(keys))!=len(keys) or set(keys)!=set(expected):raise ValueError('original results do not match the exact inventory')
    if isinstance(data,dict) and data.get('selected',len(expected))!=len(expected):raise ValueError('original selected count differs')
    return normalized


def run(target,request,cli_sha256):
    binding=target.get('standards',{}).get(request['id'])
    if not binding:return dict(id=request['id'],token=request['token'],status='blocked',reason='missing explicit original harness/inventory binding')
    if binding['cli_sha256']!=cli_sha256:raise ValueError('original suite binding belongs to another installed CLI')
    kind=KINDS[request['id']]
    if binding['kind']!=kind:raise ValueError('wrong original suite kind')
    path=Path(binding['result']);inventory_path=Path(binding['inventory'])
    inventory_raw=inventory_path.read_bytes()
    if hashlib.sha256(inventory_raw).hexdigest()!=binding['inventory_sha256']:raise ValueError('original inventory identity changed')
    inventory=json.loads(inventory_raw)
    if request.get('inventory_size') is not None and len(inventory)!=request['inventory_size']:
        raise ValueError('original inventory differs from the frozen matrix selection')
    started=time.monotonic();reuse=binding.get('reuse') is True
    if not reuse:
        argv=binding.get('argv')
        if not isinstance(argv,list) or not argv or not all(isinstance(v,str) and v for v in argv):raise ValueError('original harness requires a concrete argv')
        # Exact argv, never shell interpolation. Existing harness owns lifecycle/cleanup.
        output=Path(binding['log_directory']);output.mkdir(parents=True,exist_ok=True)
        with (output/'stdout.log').open('wb') as stdout,(output/'stderr.log').open('wb') as stderr:
            options={'start_new_session':True} if os.name=='posix' else {'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP}
            process=subprocess.Popen(argv,cwd=binding['cwd'],stdout=stdout,stderr=stderr,**options)
            try:
                process.wait(timeout=request['timeout'])
            except subprocess.TimeoutExpired:
                # Give the original harness its finally path before terminating its tree.
                process.send_signal(signal.SIGINT if os.name=='posix' else signal.CTRL_BREAK_EVENT)
                try:process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    if os.name=='posix':os.killpg(process.pid,signal.SIGKILL)
                    else:subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],capture_output=True,timeout=10)
                    process.wait(timeout=10)
                raise
        code=process.returncode
    else:code=None
    raw=path.read_bytes();digest=hashlib.sha256(raw).hexdigest()
    if reuse and digest!=binding['result_sha256']:raise ValueError('sealed original results changed')
    cases=normalize(kind,raw,inventory)
    counts=dict(Counter(r['status'] for r in cases))
    failures=sum(v for k,v in counts.items() if k not in ['passed','skipped','not_applicable_guest_abi','expected_failure'])
    return dict(id=request['id'],token=request['token'],status='completed',
                assertions=dict(exact_inventory=True,matching_product=True,tests_passed=failures==0),
                kind=kind,selected=len(cases),completed=len(cases),counts=counts,
                seconds=time.monotonic()-started,harness_exit_code=code,
                execution='explicit immutable evidence reuse' if reuse else 'original harness execution',
                result_sha256=digest,inventory_sha256=binding['inventory_sha256'],cli_sha256=cli_sha256,
                diagnostics={'original-results.json':base64.b64encode(raw).decode(),
                             'original-inventory.json':base64.b64encode(inventory_raw).decode()},
                scope='Original assertions and exact inventory; skips remain skips and failures remain failures. Reuse is explicit and never reported as a new execution.')
