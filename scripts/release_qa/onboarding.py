# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise actual Dev data path with atomic backup and unconditional restoration."""
import hashlib,json,os,plistlib,subprocess,time
from pathlib import Path


def run(target,request):
    platform=target['platform']
    if platform not in ['macos','windows']:return dict(id=request['id'],token=request['token'],status='blocked',reason='native first-launch platform is not bound')
    cli=Path(target['cli']).resolve()
    windows=platform=='windows'
    upgrading=request['id']=='ux.previous-stable-upgrade'
    app=cli.parent if windows else cli.parents[2]
    if windows:
        if (app/'trames-channel').read_text().strip()!='dev':raise ValueError('onboarding only accepts installed Dev')
        expected=Path(os.environ['LOCALAPPDATA'])/'TramesDev'
    else:
        if plistlib.loads((app/'Contents/Info.plist').read_bytes()).get('TramesChannel')!='dev':raise ValueError('onboarding only accepts installed Dev')
        expected=Path.home()/'Library/Application Support/Trames Dev'
    data=Path(target['data_root'])
    if data!=expected or data.is_symlink() or not data.is_dir():raise ValueError('expected the real existing Dev data directory')
    if upgrading and (not target.get('stable_cli') or not Path(target['stable_cli']).is_file()):return dict(id=request['id'],token=request['token'],status='blocked',reason='missing actual installed previous Stable CLI artifact')
    def rows():
        value=json.loads(subprocess.check_output(target['inspect_argv'],timeout=30))
        return value['environments'] if windows else value
    def running(row):return row['running'] if windows else row['state']!='stopped'
    def name_of(row):
        if not windows:return row['name']
        config=row.get('config') or {}
        value=config.get('environment',{}).get('name')
        if value:return value
        # Deliberately invalid upgrade manifests must not defeat restoration.
        import re
        directory=Path(row['path']).name
        instance=data/'environments'/directory/'instance.toml'
        match=re.search(r'(?m)^name\s*=\s*"([A-Za-z0-9_-]+)"\s*$',instance.read_text())
        if not match:raise ValueError('missing registered QA identity')
        return match.group(1)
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
    def identity(root=data):
        files=[root/'config.toml',root/'cli.json']
        for pattern in ['environments/*/env.toml','environments/*/effective.toml','environments/*/grants.toml','environments/*/instance.toml','networks/*.toml']:files.extend(root.glob(pattern))
        return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()}
    backup=data.with_name(data.name+'.release-qa-backup-'+token)
    generated=data.with_name(data.name+'.release-qa-created-'+token)
    original=identity();inode=(data.stat().st_dev,data.stat().st_ino)
    checkpoint=recovery/('restore-'+token+'.json')
    state=dict(data_root=str(data),backup=str(backup),generated=str(generated),token=token,original=original,original_inode=list(inode),phase='prepared')
    def save(phase):state['phase']=phase;checkpoint.write_text(json.dumps(state,indent=2)+'\n')
    quit_manager()
    if backup.exists() or generated.exists():raise ValueError('refusing to overwrite a recovery directory')
    data.rename(backup);save('backed_up')
    restored=False;result={};started=time.monotonic();decorated=None;stable_before=None
    try:
        data.mkdir(mode=0o777 if windows else 0o700)
        if windows:interactive_access(data)
        (data/'.release-qa-owner').write_text(token)
        # Actual Dev path, with denied host grants; never an alternate TRAMES_HOME.
        (data/'config.toml').write_text('version=1\n[permission_defaults]\n'+''.join(k+'=false\n' for k in ['clipboard','files','host_cli','host_exec','host_ui','mounts','ports'])+'[permission_defaults.shares]\n')
        native_config=dict(cli=str(cli),manager=str(manager),name=name,token=token,output=str(output),mode='upgrade' if upgrading else 'fresh')
        if upgrading:
            stable=Path(target['stable_cli']).resolve()
            stable_data=Path(os.environ['LOCALAPPDATA'])/'Trames' if windows else Path.home()/'Library/Application Support/Trames'
            stable_before=identity(stable_data)
            old_env=dict(os.environ,TRAMES_HOME=str(data))
            # The override is exactly the normal Dev path, not another registry.
            with (output/'stable-create.log').open('wb') as log:
                subprocess.run([str(stable),'env','create',name,'--distro','alpine'],env=old_env,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=240)
            instances=list(data.glob('environments/*/instance.toml'))
            if len(instances)!=1:raise ValueError('Stable creation did not produce exactly one QA identity')
            directory=instances[0].parent
            manifest=directory/'env.toml' if (directory/'env.toml').is_file() else directory/'effective.toml'
            clean=manifest.read_bytes()
            decorated=(manifest,clean,None)
            text='retired_ui_layout="legacy"\n'+clean.decode('utf-8')
            text=text.replace('[resources]\n','[resources]\nretired_scheduler_hint=4\n',1)
            text+='\n[retired_launcher]\nlayout="tabs"\n'
            manifest.write_text(text);digest=hashlib.sha256(manifest.read_bytes()).hexdigest();decorated=(manifest,clean,digest)
            profiles=data/'profiles';profiles.mkdir();(profiles/'legacy.toml').write_text(request['legacy_profile_source'])
            provenance=dict(stable_cli=str(stable),stable_cli_sha256=hashlib.sha256(stable.read_bytes()).hexdigest(),dev_cli_sha256=hashlib.sha256(cli.read_bytes()).hexdigest(),stable_version=subprocess.check_output([str(stable),'--version']).decode(errors='replace').strip(),dev_version=subprocess.check_output([str(cli),'--version']).decode(errors='replace').strip(),original_manifest_path=str(manifest.relative_to(data)),original_manifest=clean.decode(),decorated_manifest=text,legacy_profile=request['legacy_profile_source'],scope='Actual installed Stable CLI creates data in the real Dev path, then current Dev GUI reads it. No Stable data or installed binaries replaced; no package-installer claim.')
            (output/'upgrade-prepared.json').write_text(json.dumps(provenance,indent=2)+'\n')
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
        if decorated is not None:
            manifest,clean,digest=decorated
            # A successful cold start may normalize legacy effective.toml. This
            # belongs only to our nonce-owned generated data, never the backup.
            manifest.write_bytes(clean)
        current=rows()
        if any(name_of(r)!=name for r in current):raise RuntimeError('unexpected environment in QA data; original backup retained at '+str(backup))
        for row in current:
            if running(row):subprocess.run([str(cli),'env','stop',name],check=True,capture_output=True,timeout=60)
        quit_manager();data.rename(generated);backup.rename(data)
        if identity()!=original or (data.stat().st_dev,data.stat().st_ino)!=inode:raise RuntimeError('restored Dev identity differs; preserved both directories for recovery')
        if stable_before is not None and identity(stable_data)!=stable_before:raise RuntimeError('Stable configuration changed unexpectedly')
        restored=True;save('restored')
        if (generated/'.release-qa-owner').read_text()!=token:raise RuntimeError('generated QA ownership marker differs')
        import tarfile,shutil
        with tarfile.open(output/'created-data.tar.gz','w:gz') as archive:archive.add(generated,arcname='first-launch-data')
        shutil.rmtree(generated)
        if not windows:subprocess.run(['/usr/bin/open','-a',str(app)],check=True,capture_output=True,timeout=15)
    result.update(id=request['id'],token=token,restored_original_data=restored,scope=('real Stable-created data in the normal Dev path with retired fields' if upgrading else 'real installed Dev path; temporary empty registry with denied host grants')+'; original data restored; no package-installer claim')
    result.setdefault('assertions',{})['original_data_restored']=restored
    if upgrading:
        result['assertions']['previous_stable_data_created']=decorated is not None
        result['assertions']['stable_data_unchanged']=stable_before is not None and identity(stable_data)==stable_before
    result['restoration_checkpoint']=state
    import base64
    result['diagnostics']={p.name:base64.b64encode(p.read_bytes()).decode() for p in output.iterdir() if p.is_file() and p.suffix in ['.png','.log','.json']}
    return result
