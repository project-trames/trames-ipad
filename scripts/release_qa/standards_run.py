#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Execute original libc-test harness, retaining actual exit codes (make discards them)."""
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def ltp_status(code):
    # Upstream LTP exit values are bit flags, including warnings and TBROK.
    if code==0:return 'passed'
    if code>0:
        for bit,status in [(1,'failed'),(2,'broken'),(4,'warning'),(32,'skipped')]:
            if code&bit:return status
    return 'failed'


def libc(root, output):
    root=Path(root).resolve();output=Path(output).resolve();output.mkdir(exist_ok=True)
    p=subprocess.run(['make','-s','debug','B=build','CC=gcc'],cwd=root,capture_output=True,text=True,timeout=30)
    listings=[s for s in p.stdout.splitlines() if s.startswith('BINS ')]
    if p.returncode or len(listings)!=1:raise RuntimeError('missing original make binary inventory: '+str(p.returncode)+' '+p.stderr[-4096:]+' '+p.stdout[-4096:])
    names=listings[0].split()[1:]
    def run(name):
        binary=root/name
        row=dict(case=name,status='build_failed',binary_sha256=None)
        if not binary.is_file():return row
        row['binary_sha256']=hashlib.sha256(binary.read_bytes()).hexdigest()
        started=time.monotonic()
        process=subprocess.Popen([str(root/'build/common/runtest.exe'),'-t','5',str(binary)],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            try:
                stdout,_=process.communicate(timeout=15)
                row.update(status='passed' if process.returncode==0 else 'failed',exit_code=process.returncode)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid,signal.SIGKILL);stdout,_=process.communicate();row.update(status='timed_out',exit_code=process.returncode)
        finally:
            try:os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            process.wait()
        path=output/(name.replace('/','_')+'.log');path.write_bytes(stdout)
        row.update(seconds=time.monotonic()-started,output=stdout.decode(errors='replace')[-32768:],log_sha256=hashlib.sha256(stdout).hexdigest())
        return row
    # Preserve upstream ordering: dynamic/static variants are not run concurrently.
    rows=[]
    for index,name in enumerate(names):
        rows.append(run(name))
        if index%25==0:
            print('libc-test progress',index+1,len(names),flush=True)
            (output/'partial.json').write_text(json.dumps(rows,indent=2)+'\n')
    from collections import Counter
    result=dict(suite='original libc-test',revision='63e36e934e8f2bedf645303a90b64098e2af6c8f',selected=len(names),counts=dict(Counter(r['status'] for r in rows)),cases=rows,oracle='original runtest exit code; warnings retained verbatim; no fixture/syscall assertions modified')
    (output/'results.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='cases'}),flush=True)


def ltp(root, output):
    import tempfile
    root=Path(root).resolve();output=Path(output).resolve();output.mkdir(exist_ok=True)
    names=['fork/fork01','mmap/mmap01','mprotect/mprotect01','pipe/pipe01','fsync/fsync01','rename/rename01','flock/flock01','epoll_wait/epoll_wait01','getrandom/getrandom01','clock_gettime/clock_gettime01']
    rows=[]
    for name in names:
        binary=root/'testcases/kernel/syscalls'/name
        row=dict(case=name,status='build_failed')
        if binary.is_file():
            row['binary_sha256']=hashlib.sha256(binary.read_bytes()).hexdigest()
            with tempfile.TemporaryDirectory(prefix='tqa-ltp-') as scratch:
                env=dict(os.environ,TMPDIR=scratch)
                argv=['unshare','--mount','--net','--pid','--fork','--mount-proc','/bin/sh','-ec','mount --make-rprivate /; ip link set lo up; "$@" & child=$!; wait "$child"','ltp',str(binary)]
                p=subprocess.Popen(argv,cwd=scratch,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
                try:
                    try:
                        stdout,_=p.communicate(timeout=60)
                        row.update(exit_code=p.returncode,status=ltp_status(p.returncode))
                    except subprocess.TimeoutExpired:
                        os.killpg(p.pid,signal.SIGKILL);stdout,_=p.communicate();row.update(exit_code=p.returncode,status='timed_out')
                finally:
                    try:os.killpg(p.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    p.wait()
                row['output']=stdout.decode(errors='replace')[-65536:]
                (output/(name.replace('/','_')+'.log')).write_bytes(stdout)
        rows.append(row)
        print(name,row['status'],flush=True)
    from collections import Counter
    result=dict(suite='original LTP selected syscall cases',revision='d2550ffbbcfe163212cd7e9c132db65ae0fa06ed',selected=len(names),counts=dict(Counter(r['status'] for r in rows)),cases=rows)
    (output/'results.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='cases'}),flush=True)


if __name__=='__main__':
    if sys.argv[1]=='ltp':ltp(sys.argv[2],sys.argv[3])
    else:libc(sys.argv[1],sys.argv[2])
