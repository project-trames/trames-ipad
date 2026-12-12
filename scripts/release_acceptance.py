#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""On-demand product acceptance mode of run-release-gate; no daily CI hook."""
import argparse
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
ACCEPTANCE = ROOT / 'runtime/tests/acceptance'
PLATFORMS = ['macos', 'windows', 'linux', 'ipad', 'android']


def toml(path):
    try:
        import tomllib
    except ImportError:
        try:
            import tomli as tomllib
        except ImportError:
            raise ValueError('Python <3.11 requires the optional test dependency tomli; see tests/release-gate/requirements.txt')
    with path.open('rb') as stream:
        return tomllib.load(stream)


def matrix(path):
    data = toml(path)
    if data.get('schema_version') != 1 or data.get('manual_only') is not True:
        raise ValueError('expected a manual-only release matrix v1')
    seen = set()
    cli = json.loads((path.parent/'cli.json').read_text())
    extra = json.loads((path.parent/'release/workflows.json').read_text())
    workflows = {c['id']: c for c in cli['cases'] + extra['cases']}
    for case in data['cases']:
        name = case['id']
        if name in seen or not name or set(case['platforms']) - set(PLATFORMS):
            raise ValueError('duplicate/invalid matrix case: ' + name)
        seen.add(name)
        if case['driver'] not in ['cli', 'firefox', 'web', 'graphics', 'code-server', 'micro', 'clipboard', 'onboarding', 'host-check', 'original-suite', 'lifecycle', 'contract', 'manual', 'blocked']:
            raise ValueError('unknown workload driver: ' + name)
        if case['driver'] == 'cli':
            if name not in workflows:
                raise ValueError('missing shared CLI case: ' + name)
            case['workflow'] = workflows[name]
            if set(case.get('artifact_sha256', {})) != set(workflows[name].get('artifacts', [])):
                raise ValueError('CLI artifact integrity contract is incomplete: ' + name)
    return data


def verify(case, result, folder):
    if result.get('id') != case['id']:
        raise ValueError('adapter returned the wrong case')
    for name, raw in result.pop('transport_logs', {}).items():
        (folder/('transport-'+name+'.log')).write_bytes(base64.b64decode(raw, validate=True))
    for name, raw in result.pop('diagnostics', {}).items():
        if Path(name).name != name:
            raise ValueError('diagnostic filename must not escape the case')
        (folder/name).write_bytes(base64.b64decode(raw, validate=True))
    if case['driver'] == 'cli' and 'stdout' in result:
        for name in ['stdout', 'stderr']:
            (folder/name).write_bytes(base64.b64decode(result.get(name,''), validate=True))
    if case['driver'] == 'cli' and result['status'] == 'completed':
        workflow = case['workflow']
        ok = result['exit_code'] == workflow.get('exit_code', 0)
        for name in ['stdout', 'stderr']:
            data = base64.b64decode(result.pop(name), validate=True)
            (folder/name).write_bytes(data)
            ok = ok and data == workflow.get(name, '').encode()
        artifacts = result.pop('artifacts', {})
        ok = ok and set(artifacts) == set(case.get('artifact_sha256', {}))
        hashes = {}
        for name, raw in artifacts.items():
            relative = Path(name).relative_to('/work')
            if '..' in relative.parts:
                raise ValueError('artifact escaped its work directory')
            data = base64.b64decode(raw, validate=True)
            target = folder/'artifacts'/relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            hashes[name] = hashlib.sha256(data).hexdigest()
            ok = ok and hashes[name] == case['artifact_sha256'].get(name)
        result.update(status='passed' if ok else 'failed', artifact_sha256=hashes)
    if case['driver'] in ['firefox','graphics','code-server']:
        assertions = result.setdefault('assertions', {})
        png = result.pop('native_png', None)
        if png:
            data = base64.b64decode(png, validate=True)
            (folder/'native.png').write_bytes(data)
            import runpy
            metrics=runpy.run_path(str(ROOT/'scripts/release_qa/pixels.py'))['content_pixels' if case.get('pixel_oracle')=='content' else 'marker_pixels'](data)
            assertions['native_pixels']=metrics.pop('passed') and not result.get('native_capture_error')
            result['image']=metrics
            if case.get('native_resize'):
                window=result.get('native_resize_window',{})
                assertions['native_resize']=window.get('resize_requested') is True and (window.get('width'),window.get('height')) != (window.get('before_width'),window.get('before_height')) and abs(window.get('width',0)-900)<=16 and abs(window.get('height',0)-600)<=16
        else:
            assertions['native_pixels'] = False
        if result['status'] == 'completed':
            result['status'] = 'passed' if all(assertions.get(k) is True for k in case['assertions']) else 'failed'
    if case['driver'] in ['contract','web','lifecycle','micro','clipboard','onboarding','host-check','original-suite'] and result['status'] == 'completed':
        result['status'] = 'passed' if all(result.get('assertions', {}).get(k) is True for k in case['assertions']) else 'failed'
    return result


def main(argv, core):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--platform', default='all', help='comma separated product platforms')
    p.add_argument('--suite', action='append', default=[], help='suite or comma separated suites')
    p.add_argument('--release', action='store_true', help='include later phases and the manual checklist; never implies publishing')
    p.add_argument('--targets', type=Path, help='operator-owned TOML target bindings; no device guessing')
    p.add_argument('--target', action='append', default=[], help='select named target(s) when a platform has several')
    p.add_argument('--matrix', type=Path, default=ACCEPTANCE/'release-matrix.toml')
    p.add_argument('--output', type=Path, default=ROOT/'target/release-acceptance')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--execute', action='store_true')
    mode.add_argument('--dry-run', action='store_true')
    p.add_argument('--list', action='store_true')
    args = p.parse_args(argv)
    try:
        spec = matrix(args.matrix)
        platforms = PLATFORMS if args.platform == 'all' else args.platform.split(',')
        if not platforms or set(platforms) - set(PLATFORMS):
            raise ValueError('unknown platform selection')
        suites = set(s for value in args.suite for s in value.split(','))
        if suites - {c['suite'] for c in spec['cases']}:
            raise ValueError('unknown suite selection')
        cases = [c for c in spec['cases'] if c['suite'] in suites] if suites else [c for c in spec['cases'] if args.release or c['priority'] == 'p0']
        bindings = toml(args.targets).get('targets', {}) if args.targets else {}
        if set(args.target) - set(bindings):
            raise ValueError('unknown target selection')
        rows = []
        groups = {}
        for platform in platforms:
            chosen = {n:t for n,t in bindings.items() if t['platform'] == platform and (not args.target or n in args.target)}
            if len(chosen) > 1:
                raise ValueError('select one --target for platform ' + platform)
            target_name, target = next(iter(chosen.items())) if chosen else (platform, None)
            for case in cases:
                if platform not in case['platforms']:
                    continue
                row = dict(id=case['id']+'.'+target_name, case=case['id'], platform=platform, target=target_name, suite=case['suite'], status='not_run')
                reason = case.get('reason')
                if case['driver'] in ['blocked', 'manual']:
                    row.update(status='manual' if case['driver'] == 'manual' else 'blocked', reason=reason)
                elif target is None:
                    row.update(status='blocked', reason='missing explicit target binding')
                elif case.get('requires_gui') and platform == 'linux' and target.get('headless'):
                    row.update(status='skipped', reason='explicit headless Linux target; no native GUI')
                elif not args.execute:
                    row.update(status='planned')
                if row['status'] == 'not_run':
                    groups.setdefault(target_name, dict(target=target, cases=[]))['cases'].append((case, row))
                rows.append(row)
        if not rows:
            raise ValueError('empty scope')
        if args.list:
            for row in rows:
                print(row['id'], row['status'], row.get('reason', ''))
            return 0
        output = args.output.resolve()
        # Match the original release gate: reports can live in ignored build
        # artifacts but cannot contain/replace any source repository.
        if output == ROOT or output in ROOT.parents or output == ACCEPTANCE or output in ACCEPTANCE.parents:
            raise ValueError('output would contain/replace source')
        stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())+'-'+uuid.uuid4().hex[:8]
        report = dict(schema_version=1, acceptance_matrix=True, mode='execute' if args.execute else 'plan', run_id=stamp,
                      scope='selected suites and explicit product/device targets only', matrix_sha256=core['digest'](args.matrix),
                      selection=dict(platforms=platforms, suites=sorted(suites), full_release=args.release), results=rows,
                      inputs={str(f.resolve()):core['digest'](f) for f in [args.matrix, ACCEPTANCE/'cli.json', ACCEPTANCE/'release/guest.py', ACCEPTANCE/'release/firefox.html', ACCEPTANCE/'release/workflows.json', *sorted((ACCEPTANCE/'release').glob('*.py')), Path(__file__), ROOT/'scripts/run-release-gate.py', ACCEPTANCE.parent.parent/'crates/trames-distro/src/environment.rs', ACCEPTANCE/'fixtures/legacy-profile.toml', *sorted((ROOT/'scripts/release_qa').glob('*.*'))] if f.is_file()})
        run = output/'runs'/stamp
        run.mkdir(parents=True)
        core['receipt'](output, report)
        for name, group in groups.items():
            print('RUN', name, ','.join(c['id'] for c,_ in group['cases']), flush=True)
            folder = run/name
            folder.mkdir()
            requests = []
            for case, row in group['cases']:
                request = dict(id=case['id'], driver=case['driver'], token=uuid.uuid4().hex, timeout=case['timeout'],
                               guest_source=(ACCEPTANCE/'release/guest.py').read_text(), page=(ACCEPTANCE/'release/firefox.html').read_text())
                if case['driver'] == 'cli':
                    request['case'] = case['workflow']
                if case.get('host_browser'):request['host_browser']=True
                if case.get('memory_recovery'):request.update(memory_recovery=True,memory_source=(ROOT/'scripts/release_qa/memory_sample.py').read_text())
                if case['driver'] in ['firefox','graphics','code-server'] and group['target']['platform'] in ['macos','windows']:
                    suffix = 'macos.swift' if group['target']['platform'] == 'macos' else 'windows.ps1'
                    request['native_source'] = (ROOT/'scripts/release_qa'/('capture-'+suffix)).read_text()
                    request['pixel_probe_source']=(ROOT/'scripts/release_qa/pixels.py').read_text()
                if case['driver'] == 'graphics':
                    request['native_close']=True
                    if case.get('native_resize'):request.update(native_resize=True,native_close=False,native_input='tramesqa'+request['token'])
                    for key in ['native_title','pixel_oracle']:
                        if key in case:request[key]=case[key]
                if case['driver']=='onboarding':
                    request['host_module_source']=(ROOT/'scripts/release_qa/onboarding.py').read_text()
                    if group['target']['platform'] in ['macos','windows']:request['native_onboarding_source']=(ROOT/'scripts/release_qa'/('onboarding-macos.swift' if group['target']['platform']=='macos' else 'onboarding-windows.ps1')).read_text()
                    if group['target']['platform']=='windows':request['native_terminal_source']=(ROOT/'scripts/release_qa/capture-windows.ps1').read_text()
                    if case['id']=='ux.previous-stable-upgrade':request['legacy_profile_source']=(ACCEPTANCE/'fixtures/legacy-profile.toml').read_text()
                if case['driver']=='original-suite':
                    request['host_module_source']=(ROOT/'scripts/release_qa/original_suite.py').read_text()
                    request['inventory_size']=case.get('inventory_size',case.get('inventory_size_by_platform',{}).get(group['target']['platform']))
                if case['driver']=='host-check':request['host_module_source']=(ROOT/'scripts/release_qa/host_checks.py').read_text()
                if case['driver']=='clipboard' and group['target']['platform'] in ['macos','windows']:
                    request['native_clipboard_source']=(ROOT/'scripts/release_qa'/('clipboard-macos.swift' if group['target']['platform']=='macos' else 'clipboard-windows.ps1')).read_text()
                if case['driver'] in ['code-server','micro']:request['module_source']=(ACCEPTANCE/('release/'+case['driver'].replace('-','_')+'.py')).read_text()
                requests.append(request)
            plan = dict(target=group['target'], requests=requests)
            core['save'](folder/'plan-private.json', plan)
            command = [sys.executable, str(ROOT/'scripts/release_qa/adapter.py'), '--plan', str(folder/'plan-private.json'), '--output', str(folder)]
            status = core['execute'](command, ROOT, __import__('os').environ.copy(), folder, sum(c['timeout']+90 for c,_ in group['cases'])+60)
            receipt = folder/'adapter.json'
            data = json.loads(receipt.read_text()) if receipt.exists() else {'cases': []}
            error_path = folder/'adapter-error.json'
            adapter_error = json.loads(error_path.read_text()).get('error','') if error_path.exists() else status['status']
            received = {r['id']:r for r in data['cases']}
            for case, row in group['cases']:
                case_folder = folder/case['id']
                case_folder.mkdir()
                token = next(r['token'] for r in requests if r['id'] == case['id'])
                value = received.get(case['id'], dict(id=case['id'], token=token, status='infrastructure_error', reason='missing adapter receipt: '+adapter_error))
                try:
                    if value.get('token') != token:
                        raise ValueError('missing/wrong per-run provenance token')
                    value = verify(case, value, case_folder)
                except (ValueError, KeyError, OSError, ImportError) as error:
                    value = dict(status='infrastructure_error', reason=str(error))
                row.update(value, id=case['id']+'.'+name, output=str(case_folder))
                row['files'] = {str(f.relative_to(case_folder)):core['digest'](f) for f in case_folder.rglob('*') if f.is_file()}
                core['save'](case_folder/'result.json', row)
            for _, row in group['cases']:
                print(row['status'].upper(), row['id'], row.get('reason',''), flush=True)
            core['receipt'](output, report)
        for relative, expected in report['inputs'].items():
            if core['digest'](Path(relative)) != expected:
                for row in rows:
                    if row['status'] == 'passed':row.update(status='invalidated', reason='QA input changed during execution')
        # Preserve all logs/results even when a case failed; write a portable hash manifest.
        hashes = {str(f.relative_to(run)):core['digest'](f) for f in run.rglob('*') if f.is_file() and 'private' not in f.name}
        core['save'](run/'evidence.json', hashes)
        import zipfile
        with zipfile.ZipFile(run/'evidence.zip','w',zipfile.ZIP_DEFLATED) as archive:
            for name in hashes:
                archive.write(run/name,name)
        report['evidence_sha256'] = core['digest'](run/'evidence.zip')
        report['automated_passed'] = args.execute and bool(rows) and all(r['status'] in ['passed','manual','skipped'] for r in rows)
        core['receipt'](output, report)
        return 0 if not args.execute or report['passed'] else 1
    except (ValueError, KeyError, OSError) as error:
        p.error(str(error))
