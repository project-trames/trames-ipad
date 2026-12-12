#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Thin local/SSH desktop transport; workload/assertion definitions stay shared."""
import base64
import hashlib
import json
import os
from pathlib import Path
import queue
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import textwrap


def command(target, arguments):
    if target['platform'] == 'windows':
        return [target['cli'], 'env', 'exec', target['environment'], '--no-pty', '--', *arguments]
    return [target['cli'], '-e', target['environment'], 'exec', '--', *arguments]


def run_checked(argv, **options):
    p = subprocess.run(argv, capture_output=True, timeout=90, **options)
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors='replace')[-4096:])
    return p.stdout


def interactive_access(directory):
    # Python 3.13's Windows mkdtemp(0700) grants OWNER RIGHTS. An SSH admin
    # token can own that directory as Administrators, while the same user's
    # interactive limited token cannot read it. Grant only that named user.
    if os.name == 'nt':
        user = '*' + run_checked(['whoami', '/user', '/fo', 'csv', '/nh']).decode().strip().split(',')[-1].strip('"')
        run_checked(['icacls', str(directory), '/grant', user+':(OI)(CI)M'])

def capture(target, request, directory):
    interactive_access(directory)
    image = directory / 'native.png'
    if target['platform'] == 'macos':
        source = directory / 'capture.swift'
        source.write_text(request['native_source'])
        binary = directory / 'capture'
        run_checked(['xcrun', 'swiftc', str(source), '-o', str(binary)])
        run_checked([str(binary), request['token'], str(image), *(['--close'] if request.get('native_close') else [])])
    elif target['platform'] == 'windows':
        source = directory / 'capture.ps1'
        source.write_text(request['native_source'], encoding='utf-8-sig')
        name = 'Trames-ReleaseQA-' + request['token']
        # Capture runs in the selected user's interactive desktop, not SSH's session 0.
        task = r'''$ErrorActionPreference='Stop'
$action=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $env:TRAMES_QA_ACTION
$principal=New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
$settings=New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds 45) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $env:TRAMES_QA_TASK -Action $action -Principal $principal -Settings $settings -Force|Out-Null
try {Start-ScheduledTask -TaskName $env:TRAMES_QA_TASK;Start-Sleep -Seconds 1;while((Get-ScheduledTask -TaskName $env:TRAMES_QA_TASK).State -eq 'Running'){Start-Sleep -Milliseconds 200};if((Get-ScheduledTaskInfo -TaskName $env:TRAMES_QA_TASK).LastTaskResult -ne 0){throw 'Interactive capture failed'}} finally {Unregister-ScheduledTask -TaskName $env:TRAMES_QA_TASK -Confirm:$false}
'''
        env = dict(os.environ, TRAMES_QA_TASK=name, TRAMES_QA_ACTION='-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%s" -Token %s -Output "%s"' % (source, request['token'], image)+(' -Close' if request.get('native_close') else ''))
        run_checked(['powershell', '-NoProfile', '-Command', task], env=env)
    else:
        argv = target.get('capture_argv')
        if not argv:
            raise RuntimeError('Linux GUI capture requires an explicit compositor capture_argv')
        run_checked([s.replace('{token}', request['token']).replace('{output}', str(image)) for s in argv])
    data = image.read_bytes()
    if not data.startswith(b'\x89PNG\r\n\x1a\n') or len(data) > 32 * 1024 * 1024:
        raise ValueError('native capture is not a bounded PNG')
    return base64.b64encode(data).decode()


def script_for(request):
    root = '/tmp/trames-qa-bootstrap-' + request['token']
    source = '\n'.join(textwrap.wrap(base64.b64encode(request['guest_source'].encode()).decode(), 76))
    data = {k: v for k, v in request.items() if k not in ['guest_source', 'native_source']}
    payload = '\n'.join(textwrap.wrap(base64.b64encode(json.dumps(data).encode()).decode(), 76))
    return ('umask 077\nmkdir ' + root + '\nbase64 -d > ' + root + "/guest.py <<'TRAMES_CODE'\n" + source + '\nTRAMES_CODE\n'
            + 'base64 -d > ' + root + "/request.json <<'TRAMES_REQUEST'\n" + payload + '\nTRAMES_REQUEST\n'
            + 'python3 ' + root + '/guest.py ' + root + '/request.json\nresult=$?\nrm -rf ' + root + '\nexit "$result"\n').encode()


def one(target, request):
    with tempfile.TemporaryDirectory(prefix='trames-release-host-') as scratch:
        directory = Path(scratch)
        p = subprocess.Popen(command(target, ['/bin/sh', '-s']), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=os.name == 'posix')
        events = queue.Queue()
        logs = {'stdout': bytearray(), 'stderr': bytearray()}
        def reader(stream, name):
            for line in iter(stream.readline, b''):
                events.put((name, line))
            events.put((name, None))
        readers = [threading.Thread(target=reader, args=(p.stdout, 'stdout'), daemon=True),
                   threading.Thread(target=reader, args=(p.stderr, 'stderr'), daemon=True)]
        for thread in readers:
            thread.start()
        result = None
        png = None
        capture_error = None
        host_web = None
        closed = set()
        deadline = time.monotonic() + request['timeout'] + 90
        try:
            p.stdin.write(script_for(request))
            p.stdin.flush()
            while len(closed) != 2:
                if time.monotonic() > deadline:
                    raise TimeoutError('product exec transport exceeded its bounded deadline')
                try:
                    name, line = events.get(timeout=.2)
                except queue.Empty:
                    continue
                if line is None:
                    closed.add(name)
                    continue
                if len(logs[name]) < 4 * 1024 * 1024:
                    logs[name].extend(line[:4 * 1024 * 1024 - len(logs[name])])
                text = line.decode(errors='replace').strip()
                if text.startswith('TRAMES_QA_READY:'):
                    ready = json.loads(text.split(':', 1)[1])
                    if ready.get('token') != request['token']:
                        raise ValueError('wrong browser readiness token')
                    try:
                        if ready.get('kind') == 'web':
                            port=ready['port']
                            if not isinstance(port,int) or not 0<port<65536:raise ValueError('invalid loopback port')
                            namespace={'__name__':'shared_qa_probe'}
                            exec(compile(request['guest_source'],'shared-guest-probe','exec'),namespace)
                            host_web=namespace['probe_web'](port,request['token'])
                        else:
                            probe={}
                            exec(compile(request['pixel_probe_source'],'shared-native-pixels','exec'),probe)
                            until=time.monotonic()+20
                            while True:
                                candidate=capture(target, dict(request,native_close=False), directory)
                                if probe['marker_pixels'](base64.b64decode(candidate))['passed']:break
                                if time.monotonic()>=until:raise TimeoutError('native frame did not reach color markers')
                                time.sleep(.2)
                            png=capture(target,request,directory) if request.get('native_close') else candidate
                    except BaseException as error:
                        capture_error = repr(error)
                    # Even failed pixel captures still request graceful browser cleanup.
                    p.stdin.write(('CAPTURED:' + request['token'] + '\n').encode())
                    p.stdin.flush()
                if text.startswith('TRAMES_QA_RESULT:'):
                    if result is not None:
                        raise ValueError('duplicate workload result')
                    result = json.loads(text.split(':', 1)[1])
            code = p.wait(timeout=5)
            if result is None or code:
                raise RuntimeError('missing workload result / failed product transport: %s' % code)
            result['transport_exit_code'] = code
            if host_web:
                result.setdefault('assertions',{}).update(host_http=host_web['http'],host_websocket=host_web['websocket'])
            if png is not None:
                result['native_png'] = png
            if capture_error:
                result.update(status='failed', reason='native capture: ' + capture_error)
            return result
        except Exception as error:
            result = dict(id=request['id'], token=request['token'], status='timed_out' if isinstance(error, TimeoutError) else 'infrastructure_error', reason=repr(error))
            return result
        finally:
            if result is not None and result.get('status') not in ['completed','blocked']:
                snapshot = dict(transport_pid=p.pid, returncode=p.poll(), host=sys.platform)
                if os.name == 'posix':
                    try:
                        sample = subprocess.run(['ps','-o','pid,ppid,rss,pcpu,stat','-p',str(p.pid)], capture_output=True, timeout=3)
                        snapshot['process_sample'] = sample.stdout.decode(errors='replace')
                    except (OSError, subprocess.SubprocessError) as error:
                        snapshot['sample_error'] = repr(error)
                result.setdefault('diagnostics',{})['host-snapshot.json'] = base64.b64encode(json.dumps(snapshot).encode()).decode()
            if p.poll() is None:
                if os.name == 'posix':
                    os.killpg(p.pid, signal.SIGKILL)
                else:
                    p.kill()
            p.wait()
            for thread in readers:
                thread.join(timeout=2)
            for stream in [p.stdin, p.stdout, p.stderr]:
                stream.close()
            # Logs are bounded and returned even when the browser/case fails.
            if result is not None:
                result['transport_logs'] = {n: base64.b64encode(bytes(b)).decode() for n, b in logs.items()}


def contract(target, request):
    if request['id'] != 'config.legacy-model' or not target.get('runtime'):
        return dict(id=request['id'], token=request['token'], status='blocked', reason='missing native contract/runtime binding')
    argv = ['cargo', 'test', '--manifest-path', str(Path(target['runtime'])/'Cargo.toml'), '--locked', '-p', 'trames-distro', '--lib',
            'retired_configuration_fields_are_ignored_without_relaxing_values_or_host_grants', '--', '--nocapture']
    if os.name == 'nt':
        setup = target.get('native_build_env')
        if not setup:
            return dict(id=request['id'], token=request['token'], status='blocked', reason='Windows native build environment is not bound')
        # PowerShell's parser receives only quoted literal arguments, no shell interpolations.
        quote = lambda x: "'" + x.replace("'", "''") + "'"
        argv = ['powershell','-NoProfile','-Command', '. '+quote(setup)+'; & '+ ' '.join(quote(x) for x in argv)+'; exit $LASTEXITCODE']
    p = subprocess.run(argv, cwd=target['runtime'], capture_output=True, timeout=request['timeout'])
    passed = p.returncode == 0 and b'1 passed; 0 failed' in p.stdout
    return dict(id=request['id'], token=request['token'], status='completed' if passed else 'failed',
                assertions={key:passed for key in ['legacy_unknown_fields','invalid_known_values_rejected','host_grants_strict']},
                diagnostics={'model.stdout':base64.b64encode(p.stdout).decode(),'model.stderr':base64.b64encode(p.stderr).decode()},
                scope='shared cold parser regression; not an installed app upgrade/UI claim')

def windows_gui(target, plan):
    directory = Path(tempfile.mkdtemp(prefix='trames-release-gui-'))
    interactive_access(directory)
    source = directory/'launcher.ps1';source.write_text(plan['windows_gui_source'],encoding='utf-8-sig')
    name = 'Trames-ReleaseQA-UI-'+plan['requests'][0]['token']
    executable = str(Path(target['cli']).with_name('Trames.WinUI.exe'))
    ready=directory/'ready';stop=directory/'stop'
    seconds=min(21600,sum(r['timeout']+90 for r in plan['requests'])+120)
    action='-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%s" -Executable "%s" -Ready "%s" -Stop "%s" -Seconds %d' % (source,executable,ready,stop,seconds)
    env=dict(os.environ,TRAMES_QA_TASK=name,TRAMES_QA_ACTION=action)
    create=r"""$ErrorActionPreference='Stop'
$a=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $env:TRAMES_QA_ACTION
$p=New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
$s=New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds 21600) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $env:TRAMES_QA_TASK -Action $a -Principal $p -Settings $s -Force|Out-Null
Start-ScheduledTask -TaskName $env:TRAMES_QA_TASK
"""
    gui = dict(directory=directory,stop=stop,name=name,env=env)
    try:
        run_checked(['powershell','-NoProfile','-Command',create],env=env)
        deadline=time.monotonic()+30
        while not ready.exists():
            if time.monotonic()>=deadline:raise TimeoutError('interactive WinUI presentation helper did not start')
            time.sleep(.1)
        return gui
    except Exception:
        close_windows_gui(gui)
        raise


def close_windows_gui(gui):
    gui['stop'].touch()
    command=r"""$ErrorActionPreference='Stop'
$deadline=[DateTime]::UtcNow.AddSeconds(10)
$task=Get-ScheduledTask -TaskName $env:TRAMES_QA_TASK -ErrorAction SilentlyContinue
if($task){try {while((Get-ScheduledTask -TaskName $env:TRAMES_QA_TASK).State -eq 'Running' -and [DateTime]::UtcNow -lt $deadline){Start-Sleep -Milliseconds 200}} finally {Unregister-ScheduledTask -TaskName $env:TRAMES_QA_TASK -Confirm:$false}}
"""
    run_checked(['powershell','-NoProfile','-Command',command],env=gui['env'])
    __import__('shutil').rmtree(gui['directory'])

def is_running(row):
    if isinstance(row.get('running'), bool):
        return row['running']
    state = row.get('state')
    if state in ['running', 'running / busy']:
        return True
    if state == 'stopped':
        return False
    raise ValueError('unrecognized environment lifecycle state: ' + repr(state))


def main(plan):
    target = plan['target']
    if target.get('python_extra_path'):sys.path.insert(0,target['python_extra_path'])
    binary = Path(target['cli'])
    if target['platform'] == 'windows':
        if (binary.parent / 'trames-channel').read_text().strip() != 'dev':
            raise ValueError('Windows release QA only runs installed Dev')
        if os.environ.get('TRAMES_HOME'):
            raise ValueError('Do not override the installed Dev registry')
    metadata = dict(platform=target['platform'], cli_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(), machine=__import__('platform').machine())
    owned_start = False
    gui = None
    results = []
    try:
        if os.name == 'nt' and any(r['driver'] in ['firefox','graphics'] for r in plan['requests']):
            gui = windows_gui(target, plan)
        workloads = any(r['driver'] in ['cli', 'firefox', 'web', 'graphics'] for r in plan['requests'])
        if workloads and target.get('start_argv'):
            state = json.loads(run_checked(target['inspect_argv']))
            rows = state.get('environments', state) if isinstance(state, dict) else state
            selected = [r for r in rows if r.get('config', {}).get('environment', {}).get('name', r.get('name')) == target['environment']]
            if len(selected) != 1:
                raise ValueError('select exactly one existing environment')
            if not is_running(selected[0]):
                run_checked(target['start_argv'])
                owned_start = True
        python_ready = not workloads or subprocess.run(command(target, ['/bin/sh','-c','command -v python3']), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).returncode == 0
        for request in plan['requests']:
            try:
                if request['driver'] in ['cli','firefox'] and not python_ready:
                    result = dict(id=request['id'], token=request['token'], status='blocked', reason='offline guest fixture requires python3')
                else:
                    result = contract(target, request) if request['driver'] == 'contract' else one(target, request)
            except KeyboardInterrupt:
                raise
            except Exception as error:
                result = dict(id=request['id'], token=request['token'], status='infrastructure_error', reason=repr(error))
            results.append(result)
            print('TRAMES_HOST_RESULT:' + json.dumps(result, separators=(',', ':')), flush=True)
    finally:
        try:
            if owned_start:
                run_checked(target['stop_argv'])
        finally:
            if gui is not None:
                close_windows_gui(gui)
    if hashlib.sha256(binary.read_bytes()).hexdigest() != metadata['cli_sha256']:
        raise ValueError('product binary changed during the run; results invalidated')
    print('TRAMES_HOST_META:' + json.dumps(dict(metadata, restored_running_state=True)), flush=True)


if __name__ == '__main__':
    main(json.load(sys.stdin))
