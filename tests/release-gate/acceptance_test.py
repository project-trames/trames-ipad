#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic harness tests only; never constitute product/device acceptance."""
import base64
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
CORE=runpy.run_path(str(ROOT/'scripts/run-release-gate.py'))
QA=runpy.run_path(str(ROOT/'scripts/release_acceptance.py'))
WORKER=runpy.run_path(str(ROOT/'scripts/release_qa/desktop_worker.py'))


class AcceptanceTests(unittest.TestCase):
    def test_bootstrap_keeps_shell_tail_out_of_guest_receipts(self):
        import select
        import uuid
        for exit_shell in (True, False):
            token = uuid.uuid4().hex
            request = dict(token=token, guest_source=(
                'import sys\nprint("ready",flush=True)\n'
                'print(sys.stdin.readline().strip(),flush=True)\nsys.exit(7)\n'))
            script = WORKER['script_for'](request, exit_shell=exit_shell)
            # Split the stream right after the interpreter invocation. The
            # shell must parse the trailing commands before starting Python.
            split = script.rindex(b'/request.json') + len(b'/request.json')
            with subprocess.Popen(['/bin/sh','-s'], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE) as process:
                try:
                    process.stdin.write(script[:split])
                    process.stdin.flush()
                    process.stdin.write(script[split:])
                    process.stdin.flush()
                    self.assertTrue(select.select([process.stdout], [], [], 5)[0])
                    self.assertEqual(process.stdout.readline(), b'ready\n')
                    process.stdin.write(b'CAPTURED:test\n')
                    process.stdin.flush()
                    if not exit_shell:
                        self.assertTrue(select.select([process.stdout], [], [], 5)[0])
                        self.assertEqual(process.stdout.readline(), b'CAPTURED:test\n')
                        process.stdin.write(b'exit "$?"\n')
                        process.stdin.flush()
                    self.assertEqual(process.wait(timeout=5), 7 if exit_shell else 1)
                    if exit_shell:
                        self.assertEqual(process.stdout.read(), b'CAPTURED:test\n')
                finally:
                    if process.poll() is None:
                        process.kill()
            self.assertFalse(Path('/tmp/trames-qa-bootstrap-'+token).exists())

    def test_firefox_timeout_preserves_only_reached_milestones(self):
        from unittest.mock import patch
        guest = runpy.run_path(str(ROOT/'runtime/tests/acceptance/release/guest.py'))
        results = []
        def timeout(request, directory, *, timings):
            timings.update(first_get=2.1, page_ready=2.3)
            raise TimeoutError('no session')
        def collect(kind, result):
            results.append((kind, result))
        with patch.dict(guest['main'].__globals__, firefox=timeout, emit=collect):
            guest['main'](dict(driver='firefox', id='gui.firefox', token='test-token'))
        kind, result = results[0]
        self.assertEqual(kind, 'RESULT')
        self.assertEqual(result['status'], 'timed_out')
        self.assertEqual(result['browser_elapsed_seconds'], dict(first_get=2.1, page_ready=2.3))

    @unittest.skipUnless(os.name == 'posix', 'synthetic shell fixture is POSIX')
    def test_workspace_capture_failure_cannot_reuse_initial_browser_pixels(self):
        from unittest.mock import Mock, patch
        source = """import json
for kind in ['firefox', 'code-server']:
    print('TRAMES_QA_READY:' + json.dumps(dict(token='two-frames', kind=kind)), flush=True)
    assert input() == 'CAPTURED:two-frames'
print('TRAMES_QA_RESULT:' + json.dumps(dict(status='completed', id='apps.code-server')))
"""
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d)/'fake-cli'
            fake.write_text('#!/bin/sh\nexec /bin/sh -s\n')
            fake.chmod(0o755)
            request = dict(id='apps.code-server', token='two-frames', timeout=3,
                           driver='code-server', guest_source=source,
                           pixel_probe_source='def marker_pixels(data): return dict(passed=True)')
            capture = Mock(side_effect=[base64.b64encode(b'first').decode(), TimeoutError('second')])
            with patch.dict(WORKER['one'].__globals__, capture=capture):
                result = WORKER['one'](dict(platform='macos', cli=str(fake), environment='synthetic'), request)
            self.assertEqual(capture.call_count, 2)
            self.assertEqual(result['status'], 'failed')
            self.assertIn('second', result['native_capture_error'])
            self.assertNotIn('native_png', result)
            case = dict(id=request['id'], driver='code-server', assertions=['native_pixels'])
            self.assertFalse(QA['verify'](case, result, Path(d))['assertions']['native_pixels'])

    def test_docker_success_requires_native_callback(self):
        from unittest.mock import patch
        run = WORKER['docker_roundtrip']
        with patch.dict(run.__globals__, one=lambda *_: dict(status='completed', exit_code=0)):
            result = run({}, dict(token='test'))
        self.assertEqual(result['status'], 'failed')
        self.assertIn('network receipt', result['reason'])

    def test_fault_handler_receipt_requires_unlink_exit_and_clean_assertions(self):
        check = runpy.run_path(str(ROOT/'scripts/release_qa/gvisor-desktop.py'))['fault_exit_receipt']
        start = '[ RUN      ] FaultTest.InRange\n'
        receipt = 'TRAMES_FAULT_HANDLER_EXIT\n'
        self.assertTrue(check(0, start+receipt, ''))
        self.assertFalse(check(0, start, ''))
        self.assertFalse(check(1, start+receipt, ''))
        self.assertFalse(check(0, start+'Failure\n'+receipt, ''))
        self.assertFalse(check(0, start+receipt, 'assertion failure'))


    def test_runtime_pin_requires_matching_binary_and_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'trames.exe'
            receipt = dict(sha256={binary.name:'hash'}, build=dict(runtime_revision='a'*40))
            (binary.parent / 'installation.json').write_text(json.dumps(receipt), encoding='utf-8-sig')
            target = dict(platform='windows', expected_runtime='a'*40)
            check = WORKER['check_runtime']
            self.assertEqual(check(target, binary, 'hash'), 'a'*40)
            with self.assertRaises(ValueError): check(target, binary, 'stale')
            target['expected_runtime'] = 'b'*40
            with self.assertRaises(ValueError): check(target, binary, 'hash')

    def test_cts_device_cohorts_keep_failures_and_do_not_merge_equal_case_names(self):
        original=runpy.run_path(str(ROOT/'scripts/release_qa/original_suite.py'))
        rows=[dict(device='NVIDIA',case='dEQP-VK.case',status='Pass'),dict(device='Intel',case='dEQP-VK.case',status='Fail')]
        inventory=[['NVIDIA','dEQP-VK.case'],['Intel','dEQP-VK.case']]
        result=original['normalize']('vulkan-cts',json.dumps(dict(selected=2,cases=rows)).encode(),inventory)
        self.assertEqual([r['status'] for r in result],['passed','failed'])
        rows[1]['device']='NVIDIA'
        with self.assertRaises(ValueError):original['normalize']('vulkan-cts',json.dumps(dict(selected=2,cases=rows)).encode(),inventory)

    def test_ltp_warning_and_broken_flags_do_not_become_assertion_failures(self):
        collector=runpy.run_path(str(ROOT/'scripts/release_qa/standards_run.py'))
        original=runpy.run_path(str(ROOT/'scripts/release_qa/original_suite.py'))
        for code,status in [(0,'passed'),(1,'failed'),(2,'broken'),(4,'warning'),(6,'broken'),(32,'skipped'),(-6,'failed')]:
            self.assertEqual(collector['ltp_status'](code),status)
            data=dict(revision=original['REVISIONS']['ltp'],selected=1,cases=[dict(case='test',status='failed',exit_code=code)])
            self.assertEqual(original['normalize']('ltp',json.dumps(data).encode(),[['test']])[0]['status'],status)

    def test_dependency_ordered_execution_keeps_one_receipt_per_matrix_case(self):
        adapter=runpy.run_path(str(ROOT/'scripts/release_qa/adapter.py'))
        rows=[dict(id='audio',token='a'),dict(id='files',token='b')]
        self.assertEqual(adapter['ordered_receipts'](rows,['files','audio']),list(reversed(rows)))
        for bad in [rows[:1],rows+[rows[0]],[dict(id='other'),rows[0]]]:
            with self.assertRaises(ValueError):adapter['ordered_receipts'](bad,['files','audio'])

    def test_original_receipts_require_exact_inventory_and_keep_failures(self):
        original=runpy.run_path(str(ROOT/'scripts/release_qa/original_suite.py'))
        rows=[{'suite':'signal','case':'a','status':'passed'},{'suite':'signal','case':'b','status':'failed'}]
        inventory=[['signal','a'],['signal','b']]
        normalized=original['normalize']('gvisor',json.dumps(rows).encode(),inventory)
        self.assertEqual([r['status'] for r in normalized],['passed','failed'])
        for bad in [[],[rows[0]],[rows[0],rows[0]],[dict(rows[0],status='mystery'),rows[1]]]:
            with self.assertRaises(ValueError):original['normalize']('gvisor',json.dumps(bad).encode(),inventory)
        with self.assertRaises(ValueError):original['normalize']('gvisor',b'[]',[])

    def test_reused_original_receipt_rejects_other_product_and_changed_bytes(self):
        original=runpy.run_path(str(ROOT/'scripts/release_qa/original_suite.py'))
        import hashlib
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);raw=json.dumps([{'suite':'s','case':'a','status':'passed'}]).encode();inventory=b'[["s","a"]]'
            (p/'result').write_bytes(raw);(p/'inventory').write_bytes(inventory)
            binding=dict(kind='gvisor',reuse=True,result=str(p/'result'),result_sha256=hashlib.sha256(raw).hexdigest(),inventory=str(p/'inventory'),inventory_sha256=hashlib.sha256(inventory).hexdigest(),cli_sha256='tested-cli')
            target={'standards':{'standards.gvisor':binding}};request=dict(id='standards.gvisor',token='nonce',timeout=1)
            result=original['run'](target,request,'tested-cli')
            self.assertTrue(result['assertions']['tests_passed'])
            self.assertEqual(result['execution'],'explicit immutable evidence reuse')
            with self.assertRaises(ValueError):original['run'](target,request,'another-cli')
            (p/'result').write_bytes(raw+b' ')
            with self.assertRaises(ValueError):original['run'](target,request,'tested-cli')

    def test_original_harness_zero_exit_cannot_hide_failed_tests(self):
        original=runpy.run_path(str(ROOT/'scripts/release_qa/original_suite.py'))
        import hashlib
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);inventory=b'[["s","a"]]';(p/'inventory').write_bytes(inventory)
            script="import json;from pathlib import Path;Path('result').write_text(json.dumps([dict(suite='s',case='a',status='failed')]))"
            binding=dict(kind='gvisor',argv=[sys.executable,'-c',script],cwd=d,log_directory=str(p/'logs'),result=str(p/'result'),inventory=str(p/'inventory'),inventory_sha256=hashlib.sha256(inventory).hexdigest(),cli_sha256='tested-cli')
            result=original['run']({'standards':{'standards.gvisor':binding}},dict(id='standards.gvisor',token='nonce',timeout=5,inventory_size=1),'tested-cli')
            self.assertEqual(result['harness_exit_code'],0)
            self.assertFalse(result['assertions']['tests_passed'])
            self.assertEqual(result['counts'],{'failed':1})
            with self.assertRaises(ValueError):original['run']({'standards':{'standards.gvisor':binding}},dict(id='standards.gvisor',token='nonce',timeout=5,inventory_size=2),'tested-cli')

    def test_busy_mac_environment_is_never_claimed_as_owned_start(self):
        self.assertTrue(WORKER['is_running']({'state':'running / busy'}))
        self.assertFalse(WORKER['is_running']({'state':'stopped'}))
        self.assertTrue(WORKER['is_running']({'running':True}))
        with self.assertRaises(ValueError):WORKER['is_running']({'state':'unknown'})

    def test_content_oracle_rejects_blank_client_even_with_window_chrome(self):
        from PIL import Image
        pixels=runpy.run_path(str(ROOT/'scripts/release_qa/pixels.py'))
        for color in ['black','white','#eeeeee']:
            image=Image.new('RGB',(800,600),color)
            image.paste('blue',(0,0,800,40))
            buffer=io.BytesIO();image.save(buffer,format='PNG')
            self.assertFalse(pixels['content_pixels'](buffer.getvalue())['passed'])

    def test_restart_probe_never_stops_an_already_running_environment(self):
        from unittest.mock import patch
        request=dict(id='ux.restart-cycles',token='test',timeout=3)
        target=dict(environment='existing',inspect_argv=['inspect'])
        with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0,b'[ {"name":"existing","state":"running / busy"} ]',b'')) as run:
            result=WORKER['restart_cycles'](target,request)
            self.assertEqual(result['status'],'blocked')
            self.assertEqual(run.call_count,1)

    def test_first_launch_timeout_restores_real_directory_identity_and_bytes(self):
        from unittest.mock import patch
        module=runpy.run_path(str(ROOT/'scripts/release_qa/onboarding.py'))
        import plistlib
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);data=root/'Library/Application Support/Trames Dev';data.mkdir(parents=True)
            (data/'config.toml').write_bytes(b'original user bytes')
            inode=data.stat().st_ino
            app=root/'Trames Dev.app';cli=app/'Contents/MacOS/trames-mac-run';cli.parent.mkdir(parents=True);cli.write_text('binary')
            (app/'Contents/Info.plist').write_bytes(plistlib.dumps({'TramesChannel':'dev'}))
            target=dict(platform='macos',cli=str(cli),data_root=str(data),recovery_directory=str(root/'recovery'),inspect_argv=['inspect'])
            request=dict(id='ux.first-install',token='0123456789abcdef',native_onboarding_source='synthetic')
            def execute(argv,**kwargs):
                if len(argv)==3 and argv[1].endswith('configuration.json'):raise subprocess.TimeoutExpired(argv,360)
                return subprocess.CompletedProcess(argv,0,b'',b'')
            with patch.object(Path,'home',return_value=root),patch('subprocess.check_output',side_effect=[b'[{"name":"existing","state":"stopped"}]',b'[]']),patch('subprocess.run',side_effect=execute):
                result=module['run'](target,request)
            self.assertEqual(result['status'],'timed_out')
            self.assertTrue(result['restored_original_data'])
            self.assertEqual(data.stat().st_ino,inode)
            self.assertEqual((data/'config.toml').read_bytes(),b'original user bytes')
            self.assertFalse(list(data.parent.glob('Trames Dev.release-qa-*')))
            self.assertEqual(result['restoration_checkpoint']['phase'],'restored')

    def test_matrix_has_exact_cli_contracts_and_no_duplicate_workloads(self):
        m=QA['matrix'](ROOT/'runtime/tests/acceptance/release-matrix.toml')
        cases=[c for c in m['cases'] if c['suite']=='cli']
        self.assertEqual(len(cases),12)
        self.assertTrue(all(len(c['platforms'])==5 for c in cases))
        self.assertTrue(all(c.get('reason') for c in m['cases'] if c['driver'] in ['manual','blocked']))

    def test_plan_does_not_execute_without_explicit_flag_and_missing_binding_blocks(self):
        with tempfile.TemporaryDirectory() as d,contextlib.redirect_stdout(io.StringIO()):
            code=QA['main'](['--platform','windows','--suite','cli','--output',d],CORE)
            report=json.loads((Path(d)/'summary.json').read_text())
            self.assertEqual(code,0)
            self.assertFalse(report['passed'])
            self.assertEqual(report['counts'],{'blocked':12})
            self.assertFalse(list(Path(d).rglob('worker.stdout')))

    def test_wrong_stream_or_modified_artifact_is_not_a_pass(self):
        case=next(c for c in QA['matrix'](ROOT/'runtime/tests/acceptance/release-matrix.toml')['cases'] if c['id']=='hash.base64')
        record=dict(id=case['id'],status='completed',exit_code=0,stdout=base64.b64encode(b'hash: ok\n').decode(),stderr='',artifacts={'/work/decoded':base64.b64encode(b'corrupted').decode()})
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(QA['verify'](case,record,Path(d))['status'],'failed')

    def test_black_native_screenshot_cannot_pass_browser_dom_assertions(self):
        from PIL import Image
        image=io.BytesIO();Image.new('RGB',(32,32)).save(image,format='PNG')
        case=next(c for c in QA['matrix'](ROOT/'runtime/tests/acceptance/release-matrix.toml')['cases'] if c['id']=='gui.firefox')
        record=dict(id=case['id'],status='completed',assertions={'dom_loaded':True,'title':True,'clean_exit':True},native_png=base64.b64encode(image.getvalue()).decode())
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(QA['verify'](case,record,Path(d))['status'],'failed')

    def test_profiled_native_markers_are_checked_in_srgb(self):
        from PIL import Image, ImageCms
        image=Image.new('RGB',(64,32),(22,163,74))
        image.paste((213,57,169),(0,0,16,16));image.paste((38,139,210),(48,0,64,16))
        buffer=io.BytesIO()
        image.save(buffer,format='PNG',icc_profile=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes())
        case=next(c for c in QA['matrix'](ROOT/'runtime/tests/acceptance/release-matrix.toml')['cases'] if c['id']=='gui.firefox')
        record=dict(id=case['id'],status='completed',assertions={'dom_loaded':True,'title':True,'clean_exit':True},native_png=base64.b64encode(buffer.getvalue()).decode())
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(QA['verify'](case,record,Path(d))['status'],'passed')

    @unittest.skipUnless(os.name=='posix','synthetic shell fixture is POSIX')
    def test_contract_uses_repository_toolchain_directory(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            request={'id':'config.legacy-model','token':'test','timeout':3}
            with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0,b'1 passed; 0 failed',b'')) as run:
                result=WORKER['contract']({'runtime':d},request)
                self.assertEqual(run.call_args.kwargs['cwd'],d)
                self.assertEqual(result['status'],'completed')
                self.assertNotIn('guest-amd64',run.call_args.args[0])
                WORKER['contract']({'runtime':d,'platform':'windows','native_build_env':'tools.ps1'},request)
                self.assertIn('guest-amd64',' '.join(run.call_args.args[0]))

    @unittest.skipUnless(os.name=='posix','synthetic shell fixture is POSIX')
    def test_real_transport_keeps_literal_script_and_checks_guest_results(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);fake=root/'fake-cli'
            fake.write_text('#!'+sys.executable+'\nimport os\nos.execv("/bin/sh",["sh","-s"])\n');fake.chmod(0o755)
            request=dict(id='fixture.literal',token='0123456789abcdef',driver='cli',timeout=3,
                         guest_source=(ROOT/'runtime/tests/acceptance/release/guest.py').read_text(),
                         case={'id':'fixture.literal','requires':['/bin/sh'],'script':"printf '%s' 'a b;$(literal)'",'stdout':'a b;$(literal)'})
            result=WORKER['one']({'platform':'macos','cli':str(fake),'environment':'synthetic'},request)
            self.assertEqual(result['status'],'completed')
            self.assertEqual(base64.b64decode(result['stdout']),b'a b;$(literal)')
            self.assertEqual(result['token'],request['token'])
            self.assertFalse(Path('/tmp/trames-qa-bootstrap-'+request['token']).exists())

    @unittest.skipUnless(os.name=='posix','synthetic shell fixture is POSIX')
    def test_guest_timeout_returns_bounded_failure_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);fake=root/'fake-cli';fake.write_text('#!'+sys.executable+'\nimport os\nos.execv("/bin/sh",["sh","-s"])\n');fake.chmod(0o755)
            request=dict(id='fixture.timeout',token='1234567890abcdef',driver='cli',timeout=.1,
                         guest_source=(ROOT/'runtime/tests/acceptance/release/guest.py').read_text(),case={'requires':['/bin/sh'],'script':'sleep 10'})
            result=WORKER['one']({'platform':'macos','cli':str(fake),'environment':'synthetic'},request)
            self.assertEqual(result['status'],'timed_out')
            self.assertFalse(Path('/tmp/trames-qa-bootstrap-'+request['token']).exists())

    @unittest.skipUnless(os.name=='posix' and __import__('shutil').which('node'),'native Node synthetic fixture required')
    def test_node_web_transport_requires_real_host_and_guest_roundtrips(self):
        with tempfile.TemporaryDirectory() as d:
            fake=Path(d)/'fake-cli'
            fake.write_text('#!/bin/sh\nexec /bin/sh -s\n')
            fake.chmod(0o755)
            request=dict(id='apps.web',token='abcdef0123456789',driver='web',timeout=20,
                         guest_source=(ROOT/'runtime/tests/acceptance/release/guest.py').read_text())
            result=WORKER['one']({'platform':'macos','cli':str(fake),'environment':'synthetic'},request)
            self.assertEqual(result['status'],'completed',result.get('reason'))
            self.assertTrue(all(result['assertions'].get(k) for k in ['guest_http','guest_websocket','host_http','host_websocket','clean_exit']))

    def test_contract_assertion_labels_alone_cannot_hide_failure(self):
        case={'id':'contract.x','driver':'contract','assertions':['a','b']}
        with tempfile.TemporaryDirectory() as d:
            result=QA['verify'](case,{'id':'contract.x','status':'completed','assertions':{'a':True,'b':False}},Path(d))
            self.assertEqual(result['status'],'failed')


if __name__=='__main__':unittest.main()
