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


def host_browser(target,port,token,directory,Marionette):
    """Real host browser DOM from guest HTTP; separate temporary browser profile."""
    profile=directory/'host-browser-profile';profile.mkdir()
    firefox=Path('/Applications/Firefox.app/Contents/MacOS/firefox')
    edge=Path(os.environ.get('PROGRAMFILES(X86)',r'C:\Program Files (x86)'))/'Microsoft/Edge/Application/msedge.exe'
    url='http://127.0.0.1:%d/qa'%port
    executable=firefox if target['platform']=='macos' else edge
    if not executable.is_file():raise RuntimeError('native host Firefox/Edge is not installed')
    options={'start_new_session':True} if os.name=='posix' else {'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP}
    process=None;client=None
    with (directory/'host-browser.stdout.log').open('wb') as stdout,(directory/'host-browser.stderr.log').open('wb') as stderr:
        try:
            if target['platform']=='macos':
                import socket
                with socket.socket() as sock:sock.bind(('127.0.0.1',0));debug_port=sock.getsockname()[1]
                (profile/'user.js').write_text('user_pref("marionette.port", %d);\nuser_pref("browser.shell.checkDefaultBrowser", false);\nuser_pref("browser.startup.homepage_override.mstone", "ignore");\nuser_pref("browser.newtabpage.enabled", false);\n'%debug_port)
                process=subprocess.Popen([str(executable),'--headless','--no-remote','--profile',str(profile),'--marionette',url],stdout=stdout,stderr=stderr,**options)
                until=time.monotonic()+25
                while time.monotonic()<until:
                    try:client=Marionette(debug_port);break
                    except (OSError,EOFError):time.sleep(.1)
                if client is None:raise TimeoutError('native host Firefox did not expose Marionette')
                client.command('WebDriver:NewSession',{})
                reply=client.command('WebDriver:ExecuteScript',dict(script='return {text:document.body.innerText,agent:navigator.userAgent};',args=[],newSandbox=True))
                value=reply.get('value',reply);assert value['text'].strip()==token,'host browser DOM bytes differ'
                agent=value['agent'];client.command('Marionette:Quit',{'flags':['eAttemptQuit']});client.socket.close();client=None
                code=process.wait(timeout=15)
            else:
                argv=[str(executable),'--headless=new','--no-first-run','--no-default-browser-check','--disable-background-networking','--user-data-dir='+str(profile),'--dump-dom',url]
                process=subprocess.Popen(argv,stdout=subprocess.PIPE,stderr=stderr,**options)
                raw,_=process.communicate(timeout=40);stdout.write(raw)
                from html.parser import HTMLParser
                class Body(HTMLParser):
                    def __init__(self):super().__init__();self.inside=False;self.parts=[]
                    def handle_starttag(self,name,attrs):
                        if name=='body':self.inside=True
                    def handle_endtag(self,name):
                        if name=='body':self.inside=False
                    def handle_data(self,text):
                        if self.inside:self.parts.append(text)
                dom=Body();dom.feed(raw.decode());assert ''.join(dom.parts).strip()==token,'host Edge DOM bytes differ'
                agent='Microsoft Edge native headless; original DOM retained';code=process.returncode
            assert code==0,'native host browser did not exit cleanly'
            return dict(host_browser_dom=True,browser_clean_exit=True,path=str(executable),sha256=hashlib.sha256(executable.read_bytes()).hexdigest(),agent=agent,scope='real native host browser HTTP/DOM with temporary profile; no visible-window/pixel claim')
        finally:
            if client is not None:client.socket.close()
            if process is not None and process.poll() is None:
                if os.name=='posix':os.killpg(process.pid,signal.SIGKILL)
                else:subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],capture_output=True,timeout=10)
                process.wait(timeout=10)

def capture(target, request, directory):
    interactive_access(directory)
    image = directory / 'native.png'
    if target['platform'] == 'macos':
        source = directory / 'capture.swift'
        source.write_text(request['native_source'])
        binary = directory / 'capture'
        run_checked(['xcrun', 'swiftc', str(source), '-o', str(binary)])
        run_checked([str(binary), request['token'], str(image), *(['--close'] if request.get('native_close') else []), *(['--title='+request['native_title']] if request.get('native_title') else []), *(['--expect-absent'] if request.get('expect_absent') else []), *(['--input='+base64.b64encode(request['native_input'].encode()).decode()] if request.get('native_input') else []), *(['--resize'] if request.get('native_resize') else [])])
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
        env = dict(os.environ, TRAMES_QA_TASK=name, TRAMES_QA_ACTION='-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%s" -Token %s -Output "%s"' % (source, request['token'], image)+(' -Close' if request.get('native_close') else '')+(' -Title \"'+request['native_title'].replace('\"','`\"')+'\"' if request.get('native_title') else '')+(' -ExpectAbsent' if request.get('expect_absent') else '')+(' -InputBase64 '+base64.b64encode(request['native_input'].encode()).decode() if request.get('native_input') else '')+(' -Resize' if request.get('native_resize') else ''))
        run_checked(['powershell', '-NoProfile', '-Command', task], env=env)
    else:
        argv = target.get('capture_argv')
        if not argv:
            raise RuntimeError('Linux GUI capture requires an explicit compositor capture_argv')
        run_checked([s.replace('{token}', request['token']).replace('{output}', str(image)) for s in argv])
    if request.get('expect_absent'):return None
    data = image.read_bytes()
    if not data.startswith(b'\x89PNG\r\n\x1a\n') or len(data) > 32 * 1024 * 1024:
        raise ValueError('native capture is not a bounded PNG')
    return base64.b64encode(data).decode()


def script_for(request, *, exit_shell=True):
    root = '/tmp/trames-qa-bootstrap-' + request['token']
    source = '\n'.join(textwrap.wrap(base64.b64encode(request['guest_source'].encode()).decode(), 76))
    data = {k: v for k, v in request.items() if k not in ['guest_source', 'native_source']}
    payload = '\n'.join(textwrap.wrap(base64.b64encode(json.dumps(data).encode()).decode(), 76))
    # The bootstrap shell and guest protocol share stdin. Parse the complete
    # cleanup and exit path before Python can read the first host receipt.
    finish = 'exit "$result"' if exit_shell else 'test "$result" = 0'
    return ('umask 077\nmkdir ' + root + '\nbase64 -d > ' + root + "/guest.py <<'TRAMES_CODE'\n" + source + '\nTRAMES_CODE\n'
            + 'base64 -d > ' + root + "/request.json <<'TRAMES_REQUEST'\n" + payload + '\nTRAMES_REQUEST\n'
            + '{ python3 ' + root + '/guest.py ' + root + '/request.json; result=$?; rm -rf ' + root + '; ' + finish + '; }\n').encode()


def docker_roundtrip(target, request):
    """The host-network client asks the host to check the bridge publication."""
    import http.client
    import http.server

    token = request['token']
    verified = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(10)
            super().setup()

        def do_GET(self):
            prefix = '/' + token + '/'
            port = self.path[len(prefix):]
            if not self.path.startswith(prefix) or not port.isdecimal() or not 0 < int(port) < 65536:
                self.send_error(400)
                return
            conn = http.client.HTTPConnection('127.0.0.1', int(port), timeout=8)
            try:
                conn.request('GET', '/index.html')
                response = conn.getresponse()
                if response.status != 200 or response.read(256) != (token + '\n').encode():
                    self.send_error(502)
                    return
            finally:
                conn.close()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(('host-' + token + '\n').encode())
            verified.set()

    with http.server.HTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = one(target, dict(request, docker_host_port=server.server_port))
        finally:
            server.shutdown()
            thread.join()
    if result.get('status') == 'completed' and result.get('exit_code') == 0:
        if not verified.is_set():
            result.update(status='failed', reason='missing native Docker network receipt')
        else:
            result['assertions'] = dict(container_loopback=True, guest_published=True,
                                        host_published=True, host_network_client=True)
    return result


def one(target, request):
    with tempfile.TemporaryDirectory(prefix='trames-release-host-') as scratch:
        directory = Path(scratch)
        sampler=None
        if request.get('native_title'):
            capture(target,dict(request,expect_absent=True,native_close=False),directory)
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
        browser=None
        resized_window = None
        closed = set()
        deadline = time.monotonic() + request['timeout'] + 90
        try:
            if request.get('memory_recovery'):
                module={'__name__':'qa_memory_sample'}
                exec(compile(request['memory_source'],'qa_memory_sample.py','exec'),module)
                sampler=module['Sampler'](target)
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
                    # The initial browser frame cannot stand in for a later
                    # workspace capture. Retain the last candidate on timeout.
                    png = None
                    try:
                        if ready.get('kind')=='close':
                            png=capture(target,dict(request,native_close=True,native_input=None,native_resize=False),directory)
                        elif ready.get('kind') == 'diagnostic':
                            png=capture(target,dict(request,native_close=False),directory)
                        elif ready.get('kind') == 'web':
                            port=ready['port']
                            if not isinstance(port,int) or not 0<port<65536:raise ValueError('invalid loopback port')
                            namespace={'__name__':'shared_qa_probe'}
                            exec(compile(request['guest_source'],'shared-guest-probe','exec'),namespace)
                            host_web=namespace['probe_web'](port,request['token'])
                            if request.get('host_browser'):browser=host_browser(target,port,request['token'],directory,namespace['Marionette'])
                        else:
                            probe={}
                            exec(compile(request['pixel_probe_source'],'shared-native-pixels','exec'),probe)
                            until=time.monotonic()+20
                            while True:
                                resizing=request.get('native_resize')
                                candidate=capture(target, dict(request,native_close=False), directory)
                                png = candidate
                                if resizing:
                                    resized_window=json.loads((directory/'native.png.metadata.json').read_text(encoding='utf-8-sig'))
                                request['native_input']=None;request['native_resize']=False
                                if probe['content_pixels' if request.get('pixel_oracle')=='content' else 'marker_pixels'](base64.b64decode(candidate))['passed']:break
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
            if browser:
                result.setdefault('assertions',{}).update(host_browser_dom=browser['host_browser_dom'],browser_clean_exit=browser['browser_clean_exit'])
                result['host_browser']=browser
            for log in directory.glob('host-browser.*.log'):
                result.setdefault('diagnostics',{})[log.name]=base64.b64encode(log.read_bytes()[-262144:]).decode()
            if png is not None:
                result['native_png'] = png
            meta=directory/'native.png.metadata.json'
            if resized_window is not None:result['native_resize_window']=resized_window
            if meta.exists():result['native_window']=json.loads(meta.read_text(encoding='utf-8-sig'))
            if capture_error:
                result['native_capture_error']=capture_error
                if result.get('status')=='completed':
                    result.update(status='failed',reason='native capture: '+capture_error)
            if sampler is not None and result.get('assertions',{}).get('clean_exit') is True:
                memory=sampler.finish();result['host_memory']=memory
                result.setdefault('assertions',{}).update(memory['assertions'])
            return result
        except Exception as error:
            result = dict(id=request['id'], token=request['token'], status='timed_out' if isinstance(error, TimeoutError) else 'infrastructure_error', reason=repr(error))
            return result
        finally:
            if sampler is not None:sampler.close()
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
                try:
                    stream.close()
                except OSError as error:
                    # A broken Windows stdin pipe can fail again on flush.
                    # Keep the original failure and its transport evidence.
                    if result is None or result.get('status') == 'completed':
                        raise
                    result.setdefault('close_errors', []).append(repr(error))
            # Logs are bounded and returned even when the browser/case fails.
            if result is not None:
                result['transport_logs'] = {n: base64.b64encode(bytes(b)).decode() for n, b in logs.items()}


def contract(target, request):
    if request['id'] != 'config.legacy-model' or not target.get('runtime'):
        return dict(id=request['id'], token=request['token'], status='blocked', reason='missing native contract/runtime binding')
    # Match the installed product's Guest CLI and its source receipt.
    features = ['--features', 'guest-amd64'] if target.get('platform') == 'windows' else []
    argv = ['cargo', 'test', '--manifest-path', str(Path(target['runtime'])/'Cargo.toml'), '--locked', '-p', 'trames-distro', *features, '--lib',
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




def clipboard_roundtrip(target,request):
    available=subprocess.run(command(target,['/bin/sh','-c','command -v trames']),capture_output=True,timeout=20)
    if available.returncode:return dict(id=request['id'],token=request['token'],status='blocked',reason='missing injected guest trames control command')
    with tempfile.TemporaryDirectory(prefix='trames-qa-clipboard-') as scratch:
        directory=Path(scratch);interactive_access(directory)
        host='TramesQA '+request['token']+' 中文\nsecond line\n'
        guest='Guest '+request['token']+' 简体／繁體\nthird line\n'
        get=command(target,['/bin/sh','-c','exec trames --timeout 15s clipboard get'])
        put=command(target,['/bin/sh','-c','exec trames --timeout 15s clipboard set'])
        config=directory/'configuration.json'
        data=dict(host_text=host,guest_text=guest,get_argv=get,set_argv=put,cli=target['cli'],get_arguments=subprocess.list2cmdline(get[1:]),set_arguments=subprocess.list2cmdline(put[1:]))
        config.write_text(json.dumps(data),encoding='utf-8')
        if target['platform']=='macos':
            source=directory/'clipboard.swift';source.write_text(request['native_clipboard_source'])
            executable=directory/'clipboard';run_checked(['xcrun','swiftc',str(source),'-o',str(executable)])
            p=subprocess.run([str(executable),str(config)],capture_output=True,timeout=75)
        elif target['platform']=='windows':
            source=directory/'clipboard.ps1';source.write_text(request['native_clipboard_source'],encoding='utf-8-sig')
            name='Trames-ReleaseQA-Clipboard-'+request['token']
            action='-NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "%s" -Configuration "%s"'%(source,config)
            env=dict(os.environ,TRAMES_QA_TASK=name,TRAMES_QA_ACTION=action)
            task=r'''$ErrorActionPreference='Stop'
$a=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $env:TRAMES_QA_ACTION
$p=New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
$s=New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds 90) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $env:TRAMES_QA_TASK -Action $a -Principal $p -Settings $s -Force|Out-Null
try {Start-ScheduledTask -TaskName $env:TRAMES_QA_TASK;Start-Sleep -Seconds 1;while((Get-ScheduledTask -TaskName $env:TRAMES_QA_TASK).State -eq 'Running'){Start-Sleep -Milliseconds 200}} finally {Unregister-ScheduledTask -TaskName $env:TRAMES_QA_TASK -Confirm:$false}
'''
            run_checked(['powershell','-NoProfile','-Command',task],env=env)
            result=Path(str(config)+'.result');error=Path(str(config)+'.error.log')
            p=subprocess.CompletedProcess([],int(result.read_text()) if result.exists() else 2,b'',error.read_bytes() if error.exists() else b'')
        else:return dict(id=request['id'],token=request['token'],status='blocked',reason='native clipboard adapter is not bound for this platform')
        return dict(id=request['id'],token=request['token'],status='completed' if p.returncode==0 else 'failed',assertions=dict(host_to_guest=p.returncode==0,guest_to_host=p.returncode==0,clipboard_restored=p.returncode==0),diagnostics={'native-clipboard.log':base64.b64encode(p.stdout+p.stderr).decode()},scope='native clipboard and real guest CLI UTF-8/multiline exchange; original clipboard formats preserved')

def restart_cycles(target,request):
    def state():
        value=json.loads(run_checked(target['inspect_argv']))
        rows=value.get('environments',value) if isinstance(value,dict) else value
        selected=[r for r in rows if r.get('config',{}).get('environment',{}).get('name',r.get('name'))==target['environment']]
        if len(selected)!=1:raise ValueError('existing lifecycle target is not unique')
        return selected[0]
    original=state()
    if is_running(original):return dict(id=request['id'],token=request['token'],status='blocked',reason='restart test requires the existing Dev target to be idle; will not stop an already running workload')
    config=original.get('config');owned=False;cycles=[]
    try:
        for _ in range(5):
            started=time.monotonic()
            run_checked(target['start_argv']);owned=True
            assert is_running(state()),'start did not produce a running target'
            output=run_checked(command(target,['/bin/sh','-ec','printf "%s" '+shlex.quote(request['token'])]))
            assert output==request['token'].encode(),'command bytes differ after start'
            run_checked(target['stop_argv']);owned=False
            row=state();assert not is_running(row),'resident remains running after stop'
            assert row.get('config')==config,'lifecycle test changed configuration'
            cycles.append(dict(seconds=time.monotonic()-started,command_exact=True,stopped=True))
        return dict(id=request['id'],token=request['token'],status='completed',assertions=dict(five_cycles=len(cycles)==5,exact_command_output=True,stopped_after_each=True,configuration_unchanged=True),cycles=cycles,scope='five real Dev resident cycles; no GUI/memory-recovery claim')
    finally:
        if owned:run_checked(target['stop_argv'])

def check_runtime(target, binary, cli_hash):
    import re
    expected = target['expected_runtime']
    if not re.fullmatch('[0-9a-f]{40}', expected):
        raise ValueError('expected_runtime requires a full commit ID')
    if target['platform'] == 'windows':
        receipt = json.loads((binary.parent / 'installation.json').read_text(encoding='utf-8-sig'))
        if receipt['sha256'][binary.name] != cli_hash:
            raise ValueError('installed CLI differs from installation receipt')
        actual = receipt['build']['runtime_revision']
    elif target['platform'] == 'macos':
        actual = run_checked([str(binary), '--version']).decode().strip().split(' runtime ')[-1]
    else:
        raise ValueError('unsupported Runtime identity source')
    if actual != expected:
        raise ValueError(f'installed Runtime {actual} differs from expected {expected}')
    return actual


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
    if 'expected_runtime' in target:
        metadata['runtime_revision'] = check_runtime(target, binary, metadata['cli_sha256'])
    gui_binary=binary.parent/'Trames.WinUI.dll'
    if target['platform']=='windows' and gui_binary.is_file():
        metadata['gui_sha256']=hashlib.sha256(gui_binary.read_bytes()).hexdigest()
    owned_start = False
    gui = None
    results = []
    try:
        if os.name == 'nt' and any(r['driver'] in ['firefox','graphics','code-server','clipboard'] for r in plan['requests']):
            gui = windows_gui(target, plan)
        workloads = any(r['driver'] in ['cli', 'firefox', 'web', 'graphics', 'code-server', 'micro', 'clipboard'] for r in plan['requests'])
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
        ordered=sorted(plan['requests'],key=lambda r:0 if r['driver'] not in ['host-check','lifecycle','onboarding'] else 1 if r['driver'] in ['host-check','lifecycle'] else 2)
        for request in ordered:
            try:
                if request['driver'] in ['host-check','lifecycle','onboarding'] and owned_start:
                    run_checked(target['stop_argv']);owned_start=False
                if request['driver'] not in ['contract','lifecycle','clipboard','onboarding','host-check','original-suite'] and not python_ready:
                    result = dict(id=request['id'], token=request['token'], status='blocked', reason='offline guest fixture requires python3')
                elif request.get('memory_recovery') and not owned_start:
                    result=dict(id=request['id'],token=request['token'],status='blocked',reason='memory baseline requires the Dev guest started by this QA run, without user-owned workloads')
                else:
                    if request['driver']=='host-check':
                        module={'__name__':'qa_host_files'}
                        exec(compile(request['host_module_source'],'qa_host_checks.py','exec'),module)
                        result=module['run'](target,request)
                    elif request['id']=='apps.docker':
                        result=docker_roundtrip(target,request)
                    elif request['driver']=='original-suite':
                        module={'__name__':'qa_original_suite'}
                        exec(compile(request['host_module_source'],'qa_original_suite.py','exec'),module)
                        result=module['run'](target,request,metadata['cli_sha256'])
                    elif request['driver']=='onboarding':
                        if gui is not None:close_windows_gui(gui);gui=None
                        module={'__name__':'qa_onboarding'}
                        exec(compile(request['host_module_source'],'qa_onboarding.py','exec'),module)
                        result=module['run'](target,request)
                    else:
                        result = clipboard_roundtrip(target,request) if request['driver']=='clipboard' else restart_cycles(target,request) if request['driver']=='lifecycle' else contract(target, request) if request['driver'] == 'contract' else one(target, request)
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
    if metadata.get('gui_sha256') and hashlib.sha256(gui_binary.read_bytes()).hexdigest()!=metadata['gui_sha256']:
        raise ValueError('product GUI changed during the run; results invalidated')
    print('TRAMES_HOST_META:' + json.dumps(dict(metadata, restored_running_state=True)), flush=True)


if __name__ == '__main__':
    main(json.load(sys.stdin))
