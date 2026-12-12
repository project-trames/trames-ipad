# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise actual Dev data path with atomic backup and unconditional restoration."""
import hashlib,json,os,plistlib,subprocess,time
from pathlib import Path


def run(target,request):
    platform=target['platform']
    if platform not in ['macos','windows']:return dict(id=request['id'],token=request['token'],status='blocked',reason='native first-launch platform is not bound')
    cli=Path(target['cli']).resolve()
    windows=platform=='windows'
    app=cli.parent if windows else cli.parents[2]
    if windows:
        if (app/'trames-channel').read_text().strip()!='dev':raise ValueError('onboarding only accepts installed Dev')
        expected=Path(os.environ['LOCALAPPDATA'])/'TramesDev'
    else:
        if plistlib.loads((app/'Contents/Info.plist').read_bytes()).get('TramesChannel')!='dev':raise ValueError('onboarding only accepts installed Dev')
        expected=Path.home()/'Library/Application Support/Trames Dev'
    data=Path(target['data_root'])
    if data!=expected or data.is_symlink() or not data.is_dir():raise ValueError('expected the real existing Dev data directory')
    def rows():
        value=json.loads(subprocess.check_output(target['inspect_argv']))
        return value['environments'] if windows else value
    def running(row):return row['running'] if windows else row['state']!='stopped'
    def name_of(row):return row['config']['environment']['name'] if windows else row['name']
    if any(running(r) for r in rows()):return dict(id=request['id'],token=request['token'],status='blocked',reason='fresh first-launch test requires all existing Dev environments idle')
    token=request['token'];name='qafirst-'+token[:12]
    recovery=Path(target['recovery_directory']).resolve();recovery.mkdir(parents=True,exist_ok=True)
    output=recovery/token;output.mkdir()
    quote=lambda value:"'"+str(value).replace("'","''")+"'"
    manager=app/'Trames.WinUI.exe' if windows else app
    def manager_count():
        code="@(Get-Process 'Trames.WinUI' -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq "+quote(manager)+"}).Count"
        return int(subprocess.check_output(['powershell','-NoProfile','-Command',code]))
    if windows and manager_count():return dict(id=request['id'],token=token,status='blocked',reason='an existing Dev manager is open; will not discard its in-memory state during first-launch reset')
    source=output/('onboarding.ps1' if windows else 'onboarding.swift')
    source.write_text(request['native_onboarding_source'],encoding='utf-8-sig' if windows else 'utf-8')
    native=source if windows else output/'onboarding'
    if not windows:
        p=subprocess.run(['xcrun','swiftc','-module-cache-path',str(recovery/'swift-cache'),str(source),'-o',str(native)],capture_output=True,timeout=90)
        (output/'compile.log').write_bytes(p.stdout+p.stderr)
        if p.returncode:raise RuntimeError('native first-launch helper did not compile')
    def quit_manager():
        if not windows:subprocess.run([str(native),'--quit',str(app)],check=True,capture_output=True,timeout=15);return
        if manager_count()==0:return
        record=output/'native-manager.json'
        if not record.exists():
            if manager_count():raise RuntimeError('unowned Dev manager appeared; refusing to terminate it')
            return
        command="$v=Get-Content -Raw -LiteralPath "+quote(record)+" | ConvertFrom-Json;$p=Get-Process -Id $v.pid -ErrorAction SilentlyContinue;if($p){if($p.Path -ne "+quote(manager)+" -or [string]$p.StartTime.ToUniversalTime().Ticks -ne $v.start_ticks){throw 'QA GUI process identity differs'};$null=$p.CloseMainWindow();if(-not $p.WaitForExit(3000)){$p.Kill();$p.WaitForExit()}};exit 0"
        subprocess.run(['powershell','-NoProfile','-Command',command],check=True,capture_output=True,timeout=15)
    def interactive_access(path):
        user='*'+subprocess.check_output(['whoami','/user','/fo','csv','/nh']).decode().strip().split(',')[-1].strip('"')
        subprocess.run(['icacls',str(path),'/grant',user+':(OI)(CI)M'],check=True,capture_output=True,timeout=15)
    def execute_native(config,log):
        if not windows:return subprocess.run([str(native),str(config),str(app)],stdout=log,stderr=subprocess.STDOUT,timeout=360)
        interactive_access(output);interactive_access(data)
        task='Trames-ReleaseQA-FirstLaunch-'+token
        action='-NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "%s" -Configuration "%s"'%(source,config)
        env=dict(os.environ,TRAMES_QA_TASK=task,TRAMES_QA_ACTION=action)
        script=r'''$ErrorActionPreference='Stop'
$a=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $env:TRAMES_QA_ACTION
$p=New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
$s=New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds 390) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $env:TRAMES_QA_TASK -Action $a -Principal $p -Settings $s -Force|Out-Null
try {Start-ScheduledTask -TaskName $env:TRAMES_QA_TASK;Start-Sleep -Seconds 1;while((Get-ScheduledTask -TaskName $env:TRAMES_QA_TASK).State -eq 'Running'){Start-Sleep -Milliseconds 200};exit (Get-ScheduledTaskInfo -TaskName $env:TRAMES_QA_TASK).LastTaskResult} finally {Unregister-ScheduledTask -TaskName $env:TRAMES_QA_TASK -Confirm:$false}
'''
        try:return subprocess.run(['powershell','-NoProfile','-Command',script],env=env,stdout=log,stderr=subprocess.STDOUT,timeout=400)
        finally:
            subprocess.run(['powershell','-NoProfile','-Command',"$t=Get-ScheduledTask -TaskName $env:TRAMES_QA_TASK -ErrorAction SilentlyContinue;if($t){Stop-ScheduledTask -TaskName $env:TRAMES_QA_TASK;Unregister-ScheduledTask -TaskName $env:TRAMES_QA_TASK -Confirm:$false}"],env=env,capture_output=True,timeout=15)
    def identity():
        files=[data/'config.toml',data/'cli.json']
        for pattern in ['environments/*/env.toml','environments/*/effective.toml','environments/*/grants.toml','environments/*/instance.toml','networks/*.toml']:files.extend(data.glob(pattern))
        return {str(p.relative_to(data)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()}
    backup=data.with_name(data.name+'.release-qa-backup-'+token)
    generated=data.with_name(data.name+'.release-qa-created-'+token)
    original=identity();inode=(data.stat().st_dev,data.stat().st_ino)
    checkpoint=recovery/('restore-'+token+'.json')
    state=dict(data_root=str(data),backup=str(backup),generated=str(generated),token=token,original=original,original_inode=list(inode),phase='prepared')
    def save(phase):state['phase']=phase;checkpoint.write_text(json.dumps(state,indent=2)+'\n')
    quit_manager()
    if backup.exists() or generated.exists():raise ValueError('refusing to overwrite a recovery directory')
    data.rename(backup);save('backed_up')
    restored=False;result={};started=time.monotonic()
    try:
        data.mkdir(mode=0o777 if windows else 0o700)
        if windows:interactive_access(data)
        (data/'.release-qa-owner').write_text(token)
        # Actual Dev path, with denied host grants; never an alternate TRAMES_HOME.
        (data/'config.toml').write_text('version=1\n[permission_defaults]\n'+''.join(k+'=false\n' for k in ['clipboard','files','host_cli','host_exec','host_ui','mounts','ports'])+'[permission_defaults.shares]\n')
        native_config=dict(cli=str(cli),manager=str(manager),name=name,token=token,output=str(output))
        if windows:
            terminal=output/'terminal-capture.ps1';terminal.write_text(request['native_terminal_source'],encoding='utf-8-sig')
            native_config['terminal_capture']=str(terminal)
        config=output/'configuration.json';config.write_text(json.dumps(native_config))
        save('testing_actual_dev_path')
        with (output/'native.log').open('wb') as log:process=execute_native(config,log)
        receipt=output/'native-result.json'
        result=json.loads(receipt.read_text(encoding='utf-8-sig')) if receipt.exists() else dict(status='infrastructure_error',reason='missing native first-launch result')
        result.update(native_exit_code=process.returncode,seconds=time.monotonic()-started)
    except (subprocess.SubprocessError,OSError,ValueError) as error:
        result=dict(status='timed_out' if isinstance(error,subprocess.TimeoutExpired) else 'infrastructure_error',reason=repr(error),seconds=time.monotonic()-started)
    finally:
        save('restoring')
        owner=data/'.release-qa-owner'
        if not owner.is_file() or owner.read_text()!=token:raise RuntimeError('Dev ownership marker changed; original backup retained at '+str(backup))
        current=rows()
        if any(name_of(r)!=name for r in current):raise RuntimeError('unexpected environment in QA data; original backup retained at '+str(backup))
        for row in current:
            if running(row):subprocess.run([str(cli),'env','stop',name],check=True,capture_output=True,timeout=60)
        quit_manager();data.rename(generated);backup.rename(data)
        if identity()!=original or (data.stat().st_dev,data.stat().st_ino)!=inode:raise RuntimeError('restored Dev identity differs; preserved both directories for recovery')
        restored=True;save('restored')
        if (generated/'.release-qa-owner').read_text()!=token:raise RuntimeError('generated QA ownership marker differs')
        import tarfile,shutil
        with tarfile.open(output/'created-data.tar.gz','w:gz') as archive:archive.add(generated,arcname='first-launch-data')
        shutil.rmtree(generated)
        if not windows:subprocess.run(['/usr/bin/open','-a',str(app)],check=True,capture_output=True,timeout=15)
    result.update(id=request['id'],token=token,restored_original_data=restored,scope='real installed Dev path; temporary empty registry with denied host grants; original data restored; no package-installer claim')
    result.setdefault('assertions',{})['original_data_restored']=restored
    result['restoration_checkpoint']=state
    import base64
    result['diagnostics']={p.name:base64.b64encode(p.read_bytes()).decode() for p in output.iterdir() if p.is_file() and p.suffix in ['.png','.log','.json']}
    return result
