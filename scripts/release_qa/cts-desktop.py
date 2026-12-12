#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Original Vulkan CTS on an existing installed Dev guest, without registry clones."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shlex
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET


def parse_qpa(raw):
    rows=[];active=None;xml=[]
    for line in raw.decode(errors='replace').splitlines():
        if line.startswith('#beginTestCaseResult '):
            if active:raise ValueError('nested original CTS case')
            active=line.split(' ',1)[1].strip();xml=[]
        elif line=='#endTestCaseResult' and active:
            node=ET.fromstring('\n'.join(xml));result=node.find('Result')
            if result is None:raise ValueError('missing original CTS Result')
            rows.append(dict(case=active,status=result.attrib['StatusCode'],message=''.join(result.itertext()).strip()));active=None
        elif line.startswith('#terminateTestCaseResult') and active:
            rows.append(dict(case=active,status=line.split(' ',1)[1].strip(),message='original CTS terminated the active case'));active=None
        elif active:xml.append(line)
    return rows,active


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['cli','cases','output']:p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--environment',required=True);p.add_argument('--device',required=True)
    p.add_argument('--binary-guest',required=True);p.add_argument('--binary-sha256',required=True)
    p.add_argument('--batch-size',type=int,default=32);p.add_argument('--timeout',type=int,default=600)
    p.add_argument('--gui',action='store_true');p.add_argument('--resume',action='store_true')
    a=p.parse_args();windows=os.name=='nt'
    if not windows and sys.platform!='darwin':p.error('installed Windows/Mac Dev only')
    if os.environ.get('TRAMES_HOME'):p.error('do not override the actual Dev registry')
    if a.batch_size<1 or a.timeout<1:p.error('positive batch size and timeout required')
    cli=a.cli.resolve()
    if windows:
        if (cli.parent/'trames-channel').read_text().strip()!='dev':p.error('installed Dev marker required')
    elif plistlib.loads((cli.parents[1]/'Info.plist').read_bytes()).get('TramesChannel')!='dev':p.error('installed Mac Dev required')
    cases=a.cases.read_text().splitlines()
    if not cases or len(cases)!=len(set(cases)) or any(not n.startswith('dEQP-VK.') or n.strip()!=n for n in cases):p.error('unique original CTS case names required')
    a.output.mkdir(parents=True,exist_ok=a.resume)
    env=dict(os.environ,TRAMES_VULKAN_DEVICE=a.device)
    env.pop('TRAMES_WHPX_PROFILE',None)
    def call(args,check=True,timeout=90):
        r=subprocess.run([str(cli),*args],env=env,capture_output=True,timeout=timeout)
        if check and r.returncode:raise RuntimeError(r.stderr.decode(errors='replace')[-4096:])
        return r
    def guest(args,**kwargs):return call(['env','exec',a.environment,'--no-pty','--',*args] if windows else ['-e',a.environment,'exec','--',*args],**kwargs)
    def snapshot():
        d=json.loads(call(['env','list']+([] if windows else ['--json'])).stdout)
        rows=d['environments'] if windows else d
        matches=[r for r in rows if r.get('config',{}).get('environment',{}).get('name',r.get('name'))==a.environment]
        if len(matches)!=1:raise ValueError('exactly one existing guest required')
        return matches[0]
    row=snapshot();config=row['config']
    if row.get('running',row.get('state')!='stopped'):raise ValueError('CTS needs its existing Dev guest stopped before selecting a GPU')
    if config['resources']!={'cpus':'all','memory':'auto','memory_limit':None}:raise ValueError('all cores and auto memory required')
    if config['components']['vulkan'] is False:raise ValueError('enable existing Dev guest Vulkan with a restorable cold config first')
    plan=dict(cli_sha256=hashlib.sha256(cli.read_bytes()).hexdigest(),binary_sha256=a.binary_sha256,
              harness_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              casefile_sha256=hashlib.sha256(a.cases.read_bytes()).hexdigest(),cases=cases,device=a.device,
              environment=a.environment,config=config,batch_size=a.batch_size,timeout=a.timeout,
              scope='Selected unchanged original CTS; QPA oracle; no mustpass/certification claim')
    plan_path=a.output/'plan.json';result_path=a.output/'results.json'
    if a.resume:
        old=json.loads(plan_path.read_text());token=old.pop('token')
        if old!=plan:raise ValueError('resume cohort identity changed')
        report=json.loads(result_path.read_text())
        if report.get('infrastructure_error'):
            report.setdefault('previous_infrastructure_errors',[]).append(report['infrastructure_error'])
            report['infrastructure_error']=None
    else:token=uuid.uuid4().hex;report=dict(cases=[],attempts=[],infrastructure_error=None)
    plan['token']=token;plan_path.write_text(json.dumps(plan,indent=2)+'\n')
    pending=[n for n in cases if n not in {r['case'] for r in report['cases']}]
    def save():
        report.update(selected=len(cases),completed=len(report['cases']),remaining=len(pending),counts=dict(Counter(r['status'] for r in report['cases'])),complete=not pending and not report['infrastructure_error'])
        temp=result_path.with_suffix('.tmp');temp.write_text(json.dumps(report,indent=2)+'\n');temp.replace(result_path)
    guest_list='/opt/cts/release-qa-'+token+'.txt'
    if not a.resume:
        args=['env','put',a.environment,str(a.cases.resolve()),guest_list] if windows else ['-e',a.environment,'files','cp',str(a.cases.resolve()),'guest:'+guest_list]
        call(args,timeout=180)
    owned=False;gui=None
    try:
        if a.gui and windows:
            import runpy
            worker=runpy.run_path(str(Path(__file__).with_name('desktop_worker.py')))
            gui=worker['windows_gui'](dict(cli=str(cli)),dict(windows_gui_source=Path(__file__).with_name('windows-gui.ps1').read_text(),requests=[dict(token=token,timeout=21600)]))
        call(['env','start',a.environment]);owned=True
        actual=guest(['sha256sum',a.binary_guest]).stdout.decode().split()[0]
        if actual!=a.binary_sha256:raise ValueError('original CTS ELF hash differs')
        if guest(['sha256sum',guest_list]).stdout.decode().split()[0]!=plan['casefile_sha256']:raise ValueError('guest original case inventory differs')
        while pending:
            batch=pending[:a.batch_size];name=token+'-'+str(len(report['attempts']));batchfile='/opt/cts/'+name+'.txt';qpa='/opt/cts/'+name+'.qpa'
            # Keep argv bounded. The whole immutable inventory was imported while stopped.
            indices=[cases.index(n) for n in batch]
            guest(['python3','-c','import pathlib,sys,json;p=pathlib.Path(sys.argv[1]).read_text().splitlines();pathlib.Path(sys.argv[2]).write_text("\\n".join(p[i] for i in json.loads(sys.argv[3]))+"\\n")',guest_list,batchfile,json.dumps(indices)])
            command=[a.binary_guest,'--deqp-archive-dir=/opt/cts/data','--deqp-caselist-file='+batchfile,'--deqp-log-filename='+qpa,'--deqp-log-images=disable','--deqp-log-shader-sources=disable','--deqp-log-flush=enable','--deqp-watchdog=enable']
            shell='cd /opt/cts; export LD_LIBRARY_PATH=/opt/cts/lib VK_DRIVER_FILES=/usr/share/vulkan/icd.d/trames.json; exec '+shlex.join(command)
            started=time.monotonic()
            result=guest(['timeout','-k','5',str(a.timeout),'/bin/sh','-ec',shell],check=False,timeout=a.timeout+45)
            for suffix,raw in [('stdout',result.stdout),('stderr',result.stderr)]: (a.output/(name+'.'+suffix)).write_bytes(raw)
            exported=guest(['cat',qpa],check=False);(a.output/(name+'.qpa')).write_bytes(exported.stdout)
            rows,active=parse_qpa(exported.stdout)
            if active:rows.append(dict(case=active,status='Timeout' if result.returncode==124 else 'Crash',message='incomplete original QPA case'))
            if not rows or len({r['case'] for r in rows})!=len(rows) or any(r['case'] not in batch for r in rows):raise ValueError('missing/duplicate/unexpected original CTS results')
            report['attempts'].append(dict(name=name,exit_code=result.returncode,seconds=time.monotonic()-started,requested=len(batch)))
            report['cases'].extend(rows);done={r['case'] for r in rows};pending=[n for n in pending if n not in done]
            save();print(a.device,len(report['cases']),len(cases),report['counts'],flush=True)
    except BaseException as error:
        report['infrastructure_error']=repr(error);raise
    finally:
        try:
            if owned:call(['env','stop',a.environment])
        finally:
            if gui is not None:worker['close_windows_gui'](gui)
            save()
        if snapshot()['config']!=config:raise ValueError('CTS changed the cold configuration')
        if hashlib.sha256(cli.read_bytes()).hexdigest()!=plan['cli_sha256']:raise ValueError('product changed during CTS run')


if __name__=='__main__':main()
