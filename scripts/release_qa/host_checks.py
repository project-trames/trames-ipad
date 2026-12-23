# SPDX-License-Identifier: GPL-3.0-or-later
"""Cold configuration checks on existing Dev, with original grants/config restoration."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def run(target,request):
    cli=target['cli'];windows=target['platform']=='windows'
    def call(args,check=True,timeout=60):
        p=subprocess.run([cli,*args],capture_output=True,timeout=timeout)
        if check and p.returncode:raise RuntimeError(p.stderr.decode(errors='replace')[-3000:])
        return p
    def guest(args,**kwargs):return call(['env','exec',target['environment'],'--no-pty','--',*args] if windows else ['-e',target['environment'],'exec','--',*args],**kwargs)
    rows=json.loads(subprocess.check_output(target['inspect_argv']));rows=rows['environments'] if windows else rows
    selected=[r for r in rows if r.get('config',{}).get('environment',{}).get('name',r.get('name'))==target['environment']]
    if len(selected)!=1:raise ValueError('one existing environment required')
    row=selected[0]
    if row.get('running',row.get('state')!='stopped'):return dict(id=request['id'],token=request['token'],status='blocked',reason='cold configuration check requires selected Dev guest stopped')
    data=Path(row['path']);original={name:(data/name).read_bytes() for name in ['env.toml','effective.toml','grants.toml'] if (data/name).exists()}
    recovery=Path(target['recovery_directory'])/('host-files-'+request['token']);recovery.mkdir(parents=True)
    state=dict(environment=target['environment'],directory=str(data),original={k:base64.b64encode(v).decode() for k,v in original.items()},phase='prepared')
    checkpoint=recovery/'restore.json'
    checkpoint.write_text(json.dumps(state,indent=2)+'\n')
    expected={name:hashlib.sha256(raw).hexdigest() for name,raw in original.items() if name!='effective.toml'}
    started=False;result={};logs={}
    def changed():
        for name in expected:expected[name]=hashlib.sha256((data/name).read_bytes()).hexdigest()
        state.update(expected=expected.copy(),phase='testing');checkpoint.write_text(json.dumps(state,indent=2)+'\n')
    try:
        with tempfile.TemporaryDirectory(prefix='trames-qa-files-') as scratch:
            host=Path(scratch);nonce=request['token'];payload=('Host '+nonce+' 中文\nline two\n').encode();response=('Guest '+nonce+'\n').encode()
            (host/'input').write_bytes(payload)
            if request['id']=='ux.offline-start':
                argv=['env','config','set',target['environment'],'network.mode','none'] if windows else ['-e',target['environment'],'config','set','network.mode','none']
                if windows:argv+=['--revision',json.loads(call(['env','config','get',target['environment']]).stdout)['revision']]
                p=call(argv);logs['configure.log']=p.stdout+p.stderr;changed()
                before=time.monotonic();call(['env','start',target['environment']]);started=True
                source='import socket,sys,errno;socket.setdefaulttimeout(2)\ntry:s=socket.socket()\nexcept OSError as e:assert e.errno in [errno.EACCES,errno.EPERM,errno.ENETDOWN,errno.ENETUNREACH],e\nelse:\n try:code=s.connect_ex(("1.1.1.1",443));assert code in [errno.EACCES,errno.EPERM,errno.ENETDOWN,errno.ENETUNREACH,errno.EHOSTUNREACH],("unexpected offline TCP result",code)\n finally:s.close()\nprint(sys.argv[1])'
                p=guest(['python3','-c',source,nonce]);logs['guest.log']=p.stdout+p.stderr
                assert p.stdout==(nonce+'\n').encode()
                result=dict(status='completed',assertions=dict(local_start=True,exact_command_output=True,external_network_disabled=True),startup_and_command_seconds=time.monotonic()-before)
            else:
                rw='/mnt/trames-qa-'+nonce;ro=rw+'-ro'
                mounts=[]
                if windows and 'grants.toml' not in original:
                    raise RuntimeError('missing original Windows grants file')
                for suffix,path,mode in [('rw',rw,'rw'),('ro',ro,'ro')]:
                    alias='qa-'+nonce[:12]+'-'+suffix
                    if windows:
                        p=call(['env','grant',target['environment'],'share',alias,str(host),mode])
                        mounts.append(dict(target=path,share=alias,readonly=mode=='ro'))
                    else:
                        p=call(['env','share',target['environment'],alias,str(host),path,mode])
                    logs['share-'+suffix+'.log']=p.stdout+p.stderr
                    changed()
                if windows:
                    config=json.loads(call(['env','config','get',target['environment']]).stdout)
                    p=call(['env','config','set',target['environment'],'mounts',json.dumps(mounts),'--revision',config['revision']])
                    logs['configure.log']=p.stdout+p.stderr
                    changed()
                call(['env','start',target['environment']]);started=True
                source='import pathlib,sys,base64,errno;rw,ro,payload,response=sys.argv[1:];rw=pathlib.Path(rw);ro=pathlib.Path(ro);assert (rw/"input").read_bytes()==base64.b64decode(payload);assert (ro/"input").read_bytes()==base64.b64decode(payload);(rw/"output").write_bytes(base64.b64decode(response));\ntry:(ro/"denied").write_bytes(b"must not reach host")\nexcept OSError as e:assert e.errno in [errno.EACCES,errno.EROFS],e\nelse:raise AssertionError("read-only mount accepted write")\nprint("mounts: ok")'
                p=guest(['python3','-c',source,rw,ro,base64.b64encode(payload).decode(),base64.b64encode(response).decode()]);logs['guest.log']=p.stdout+p.stderr
                call(['env','stop',target['environment']]);started=False
                assert p.stdout==b'mounts: ok\n' and (host/'output').read_bytes()==response and not (host/'denied').exists()
                result=dict(status='completed',assertions=dict(host_to_guest=True,guest_to_host=True,readonly_enforced=True))
    except (OSError,subprocess.SubprocessError,AssertionError,ValueError,RuntimeError) as error:
        result=dict(status='failed',reason=repr(error),assertions={})
    finally:
        if started:call(['env','stop',target['environment']])
        for name,digest in expected.items():
            if hashlib.sha256((data/name).read_bytes()).hexdigest()!=digest:raise RuntimeError('concurrent config/grant edit; original backup retained at '+str(checkpoint))
        for name,raw in original.items():
            temp=data/(name+'.release-qa-restore');temp.write_bytes(raw);temp.replace(data/name)
        assert all((data/name).read_bytes()==raw for name,raw in original.items())
        state['phase']='restored';checkpoint.write_text(json.dumps(state,indent=2)+'\n')
    result.update(id=request['id'],token=request['token'],scope=('existing Dev guest cold network.mode=none; exact local command and external TCP refusal; host interfaces unchanged' if request['id']=='ux.offline-start' else 'existing Dev guest, temporary explicitly authorized host folder')+'; original cold configuration/grants restored byte for byte',diagnostics={k:base64.b64encode(v).decode() for k,v in logs.items()})
    result.setdefault('assertions',{})['configuration_restored']=True
    return result
