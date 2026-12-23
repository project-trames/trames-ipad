#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Platform binding only. Shared guest code and host assertions define acceptance."""
import argparse
import base64
import json
import os
from pathlib import Path
import plistlib
import re
import shlex
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from desktop_worker import script_for


def ordered_receipts(rows,expected):
    ids=[r['id'] for r in rows]
    if len(ids)!=len(set(ids)) or len(expected)!=len(set(expected)) or set(ids)!=set(expected):
        raise ValueError('missing/duplicate/unexpected case receipts')
    by_id={r['id']:r for r in rows}
    return [by_id[name] for name in expected]


def desktop(plan, output):
    target = plan['target']
    if target['platform'] == 'windows':plan['windows_gui_source']=(HERE/'windows-gui.ps1').read_text()
    worker = (HERE/'desktop_worker.py').read_bytes()
    remote_directory=None
    ssh=['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10',target.get('ssh','')]
    def remote_python(arguments):
        python=target.get('python','python3')
        if target['platform']=='windows':
            # These are generated test paths/code, never shell fragments from a guest.
            return '"'+python+'" '+' '.join('"'+arg+'"' for arg in arguments)
        return shlex.join([python,*arguments])
    try:
        if target.get('ssh'):
            create="import json,tempfile;print(json.dumps(tempfile.mkdtemp(prefix='trames-qa-worker-')))"
            created=subprocess.run([*ssh,remote_python(['-c',create])],capture_output=True,check=True,timeout=30)
            remote_directory=json.loads(created.stdout)
            if not isinstance(remote_directory,str) or not remote_directory.replace('\\','/').split('/')[-1].startswith('trames-qa-worker-'):
                raise ValueError('invalid owned remote QA directory')
            remote_file=remote_directory.replace('\\','/')+'/worker.py'
            subprocess.run(['scp','-q','-o','BatchMode=yes',str(HERE/'desktop_worker.py'),target['ssh']+':'+remote_file],check=True,timeout=30)
            argv=[*ssh,remote_python([remote_file])]
        else:
            argv=[sys.executable,str(HERE/'desktop_worker.py')]
        with (output/'worker.stdout').open('wb') as stdout, (output/'worker.stderr').open('wb') as stderr:
            p=subprocess.run(argv,input=json.dumps(plan).encode(),stdout=stdout,stderr=stderr,
                             timeout=sum(r['timeout']+90 for r in plan['requests'])+30)
    finally:
        if remote_directory is not None:
            cleanup='import shutil;shutil.rmtree('+repr(remote_directory)+')'
            subprocess.run([*ssh,remote_python(['-c',cleanup])],capture_output=True,check=True,timeout=30)
    text = (output/'worker.stdout').read_text(errors='replace')
    rows = [json.loads(line.split(':',1)[1]) for line in text.splitlines() if line.startswith('TRAMES_HOST_RESULT:')]
    metadata = [json.loads(line.split(':',1)[1]) for line in text.splitlines() if line.startswith('TRAMES_HOST_META:')]
    if p.returncode or len(metadata) != 1 or not metadata[0].get('restored_running_state'):
        raise RuntimeError('desktop transport/lifecycle failed; see worker logs')
    return dict(cases=rows, metadata=metadata[0])


def android(plan, output):
    target = plan['target']
    base = [target['adb'],'-s',target['serial']]
    package = target.get('package','org.trames.android')
    rows = []
    cli = [r for r in plan['requests'] if r['driver'] == 'cli']
    if cli:
        commands = [script_for(r, exit_shell=False).decode() for r in cli]
        args = ['am','instrument','-w','-r','-e','suite','command','-e','id',target['environment'],
                '-e','timeout_seconds',str(max(r['timeout'] for r in cli)+60),'-e','commands',json.dumps(commands),
                package+'.test/org.trames.android.CpuAcceptance']
        with (output/'android-command.log').open('wb') as log:
            p = subprocess.run([*base,'shell',shlex.join(args)],stdout=log,stderr=subprocess.STDOUT,
                               timeout=sum(r['timeout']+30 for r in cli)+90)
        text = (output/'android-command.log').read_text(errors='replace')
        # Instrumentation prefixes streamed output; extract actual newline-delimited
        # protocol records, never count a shell echo as acceptance.
        for line in text.splitlines():
            if line.startswith('TRAMES_QA_RESULT:'):
                rows.append(json.loads(line.split(':',1)[1]))
        if p.returncode or 'INSTRUMENTATION_CODE: -1' not in text:
            raise RuntimeError('Android app-UID transport failed; inspect android-command.log')
    for r in plan['requests']:
        if r['id'] == 'ux.android-terminal-scroll':
            args = ['am','instrument','-w','-r','-e','suite','release_scroll','-e','id',target['environment'],
                    '-e','qa_token',r['token'],package+'.test/org.trames.android.CpuAcceptance']
            with (output/'android-scroll.log').open('wb') as log:
                p = subprocess.run([*base,'shell',shlex.join(args)],stdout=log,stderr=subprocess.STDOUT,timeout=r['timeout'])
            text = (output/'android-scroll.log').read_text(errors='replace')
            matches = re.findall(r'release_qa_json=(\{[^\r\n]+\})',text)
            if p.returncode or 'INSTRUMENTATION_CODE: -1' not in text or len(matches)!=1:
                rows.append(dict(id=r['id'],token=r['token'],status='failed',reason='scroll instrumentation failed; see android-scroll.log'))
            else:
                rows.append(json.loads(matches[0]))
                for name in ['scroll-before.png','scroll-after.png']:
                    with (output/name).open('wb') as image:
                        subprocess.run([*base,'exec-out','cat','/sdcard/Android/data/'+package+'/files/acceptance/release-scroll/'+name],stdout=image,stderr=subprocess.PIPE,check=True,timeout=15)
        elif r['driver'] not in ['cli']:
            rows.append(dict(id=r['id'],token=r['token'],status='blocked',reason='no Android binding for this later-phase workload'))
    return dict(cases=rows, metadata=dict(serial=target['serial'],package=package,transport='real app UID instrumentation'))


def ipad(plan, output):
    target = plan['target']
    original = Path(target['xctestrun']).resolve()
    value = plistlib.loads(original.read_bytes())
    # XCTest passes the plan through exec's environment. Send the shared
    # agent once for the entire run, keeping every per-case input intact.
    requests = [dict(r) for r in plan['requests']]
    agents = {r.pop('guest_source') for r in requests}
    if len(agents) != 1:
        raise ValueError('iPad requires a single guest agent for this run')
    environment = {'TRAMES_RELEASE_QA':base64.b64encode(json.dumps(requests,separators=(',',':')).encode()).decode(),
                   'TRAMES_RELEASE_QA_AGENT':base64.b64encode(agents.pop().encode()).decode(),
                   'TRAMES_RELEASE_QA_ROOTFS':target['rootfs_in_app'],
                   'TRAMES_RELEASE_QA_DISTRO':target.get('distribution','alpine')}
    modified = 0
    def patch(node):
        nonlocal modified
        if isinstance(node,dict):
            if 'TestBundlePath' in node:
                node.setdefault('EnvironmentVariables',{}).update(environment)
                modified += 1
            for item in node.values():patch(item)
        elif isinstance(node,list):
            for item in node:patch(item)
    patch(value)
    if not modified:raise ValueError('xctestrun has no explicit test bundle')
    # Keep the test-run recipe alongside its original build products so __TESTROOT__
    # continues to reference the exact existing build, not the report directory.
    recipe = original.with_name('ReleaseQA-'+plan['requests'][0]['token']+'.xctestrun')
    recipe.write_bytes(plistlib.dumps(value))
    result = output/'device.xcresult'
    env = dict(os.environ,DEVELOPER_DIR=target.get('developer_dir','/Applications/Xcode.app/Contents/Developer'))
    try:
        with (output/'ipad-xctest.log').open('wb') as log:
            p = subprocess.run(['xcodebuild','test-without-building','-xctestrun',str(recipe),'-destination','id='+target['udid'],
                                '-only-testing:TramesTests/ReleaseQATests/testReleaseMatrix','-resultBundlePath',str(result)],env=env,
                               stdout=log,stderr=subprocess.STDOUT,timeout=sum(r['timeout']+90 for r in plan['requests'])+120)
        attachments=output/'attachments'
        subprocess.run(['xcrun','xcresulttool','export','attachments','--path',str(result),'--output-path',str(attachments)],env=env,capture_output=True,check=True,timeout=60)
        candidates=[]
        for f in attachments.rglob('*'):
            if f.is_file():
                try:
                    data=json.loads(f.read_bytes())
                    if isinstance(data,dict) and data.get('release_qa_protocol')==1:candidates.append(data)
                except (ValueError,UnicodeError):pass
        if len(candidates)!=1:raise RuntimeError('missing unique XCTest acceptance attachment; see xcresult/log')
        if p.returncode:raise RuntimeError('XCTest runner failed; device result is not acceptance')
        return candidates[0]
    finally:
        recipe.unlink(missing_ok=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--plan',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();plan=json.loads(a.plan.read_text());a.output.mkdir(parents=True,exist_ok=True)
    try:
        kind=plan['target']['kind']
        data={'desktop':desktop,'android':android,'ipad':ipad}[kind](plan,a.output)
        expected=[r['id'] for r in plan['requests']]
        # Workers may execute cold configuration/lifecycle actions after workloads.
        data['cases']=ordered_receipts(data['cases'],expected)
        (a.output/'adapter.json').write_text(json.dumps(data,indent=2)+'\n')
        return 0
    except BaseException as e:
        (a.output/'adapter-error.json').write_text(json.dumps({'error':repr(e)},indent=2)+'\n')
        print(repr(e),file=sys.stderr);return 2

if __name__=='__main__':raise SystemExit(main())
