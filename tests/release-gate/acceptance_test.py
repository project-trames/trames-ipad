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
            fake.write_text('#!'+sys.executable+'\n'+"""import os,sys,pathlib
 data=b""
 while not data.endswith(bytes([101,120,105,116,32,34,36,114,101,115,117,108,116,34,10])):data+=os.read(0,1)
 p=pathlib.Path(__file__).with_name("bootstrap.sh");p.write_bytes(data)
 os.execv("/bin/sh",["sh",str(p)])
 """.replace('\n ', '\n'));fake.chmod(0o755)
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
