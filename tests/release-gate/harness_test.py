#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic runner tests. Never build Trames or start a guest/device."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('release_gate', ROOT / 'scripts/run-release-gate.py')
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class HarnessTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.root = self.base / 'repo'
        self.root.mkdir()
        self.output = self.base / 'evidence'
        self.manifest = self.base / 'manifest.json'
        self.git('init', '-q')
        (self.root / 'source.txt').write_text('original\n')
        self.git('add', 'source.txt')
        self.git('-c', 'user.name=QA Fixture', '-c', 'user.email=qa@example.invalid',
                 '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
        self.task = dict(id='fixture.acceptance', repository='fixture', tier=0,
                         hosts=[gate.host_name()], engines=['none'], timeout=5,
                         argv=['{python}', '-c',
                               'import json,sys; from pathlib import Path; '
                               'Path(sys.argv[1]).write_text(json.dumps({"accepted":True}))',
                               '{output}/acceptance.json'],
                         evidence=[dict(path='{output}/acceptance.json',
                                        checks=[dict(pointer=['accepted'], equals=True)])])
        self.config = dict(schema_version=1, repositories={'fixture': dict(path='.')}, tasks=[self.task])

    def tearDown(self):
        self.temporary.cleanup()

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.root), *args], stderr=subprocess.PIPE)

    def run_gate(self, *args):
        self.manifest.write_text(json.dumps(self.config))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = gate.main(['--root', str(self.root), '--manifest', str(self.manifest),
                              '--output', str(self.output), *args])
        return code, json.loads((self.output / 'summary.json').read_text())

    def test_default_plan_and_list_cannot_execute(self):
        self.task['argv'] = ['{python}', '-c', 'raise RuntimeError("must not execute")']
        code, report = self.run_gate()
        self.assertEqual(code, 0)
        self.assertFalse(report['passed'])
        self.assertEqual(report['results'][0]['status'], 'planned')
        self.assertFalse(list(self.output.rglob('stdout.log')))
        listed = self.base / 'list-output'
        with contextlib.redirect_stdout(io.StringIO()):
            code = gate.main(['--manifest', str(self.manifest), '--list', '--output', str(listed)])
        self.assertEqual(code, 0)
        self.assertFalse(listed.exists())

    def test_acceptance_resume_and_tampered_evidence(self):
        code, first = self.run_gate('--execute')
        self.assertEqual(code, 0)
        self.assertTrue(first['passed'])
        code, second = self.run_gate('--execute', '--resume')
        self.assertEqual(code, 0)
        self.assertTrue(second['results'][0]['reused'])
        acceptance = Path(first['results'][0]['output']) / 'acceptance.json'
        acceptance.write_text('{"accepted": false}')
        code, third = self.run_gate('--execute', '--resume')
        self.assertEqual(code, 0)
        self.assertFalse(third['results'][0].get('reused', False))
        self.assertNotEqual(first['results'][0]['output'], third['results'][0]['output'])

    def test_source_untracked_input_and_log_changes_invalidate_reuse(self):
        self.run_gate('--execute')
        (self.root / 'source.txt').write_text('changed\n')
        _, changed = self.run_gate('--execute', '--resume')
        self.assertFalse(changed['results'][0].get('reused', False))
        (self.root / 'untracked.txt').write_text('new input\n')
        _, untracked = self.run_gate('--execute', '--resume')
        self.assertFalse(untracked['results'][0].get('reused', False))
        (Path(untracked['results'][0]['output']) / 'stdout.log').unlink()
        _, missing = self.run_gate('--execute', '--resume')
        self.assertFalse(missing['results'][0].get('reused', False))

    def test_zero_exit_with_false_missing_or_wrong_type_assertion_fails(self):
        for payload in ('{"accepted":false}', '{}', '{"accepted":1}'):
            with self.subTest(payload=payload):
                self.task['argv'][2] = 'from pathlib import Path; import sys; Path(sys.argv[1]).write_text(' + repr(payload) + ')'
                code, report = self.run_gate('--execute')
                self.assertEqual(code, 1)
                self.assertEqual(report['results'][0]['status'], 'failed')
                self.assertFalse(report['passed'])

    def test_blocker_and_missing_input_never_pass(self):
        del self.task['argv']
        self.task['blocked'] = 'engine adapter is not connected'
        code, report = self.run_gate('--execute')
        self.assertEqual(code, 1)
        self.assertEqual(report['results'][0]['status'], 'blocked')
        del self.task['blocked']
        self.task['argv'] = ['{python}', '-c', 'raise RuntimeError("must not execute")']
        self.task['inputs'] = ['rootfs']
        code, report = self.run_gate('--execute')
        self.assertEqual(code, 1)
        self.assertIn('rootfs', report['results'][0]['reason'])

    def test_changed_external_fixture_invalidates_cache(self):
        fixture = self.base / 'rootfs'
        fixture.mkdir()
        (fixture / 'payload').write_text('v1')
        self.task['inputs'] = ['rootfs']
        binding = 'rootfs=' + str(fixture)
        self.run_gate('--execute', '--input', binding)
        _, cached = self.run_gate('--execute', '--input', binding, '--resume')
        self.assertTrue(cached['results'][0]['reused'])
        (fixture / 'payload').write_text('v2')
        _, changed = self.run_gate('--execute', '--input', binding, '--resume')
        self.assertFalse(changed['results'][0].get('reused', False))

    def test_source_changes_during_execution_stop_following_tasks(self):
        self.task['argv'] = ['{python}', '-c', 'from pathlib import Path; Path("source.txt").write_text("modified")']
        self.task['evidence'] = []
        self.config['tasks'].append(dict(self.task, id='fixture.second'))
        code, report = self.run_gate('--execute')
        self.assertEqual(code, 1)
        self.assertEqual([r['status'] for r in report['results']], ['invalidated', 'not_run'])

    def test_fixture_changes_during_execution_invalidate_result(self):
        fixture = self.base / 'rootfs'
        fixture.write_text('original')
        self.task['inputs'] = ['rootfs']
        self.task['argv'] = ['{python}', '-c',
                            'from pathlib import Path; import sys; Path(sys.argv[1]).write_text("modified")',
                            '{input:rootfs}']
        self.task['evidence'] = []
        code, report = self.run_gate('--execute', '--input', 'rootfs=' + str(fixture))
        self.assertEqual(code, 1)
        self.assertEqual(report['results'][0]['status'], 'invalidated')

    def test_interruption_preserves_receipt(self):
        with mock.patch.object(gate, 'execute', side_effect=KeyboardInterrupt):
            code, report = self.run_gate('--execute')
        self.assertEqual(code, 130)
        self.assertEqual(report['results'][0]['status'], 'interrupted')
        self.assertFalse(report['passed'])

    def test_workflow_zero_exit_requires_complete_nested_receipt(self):
        adapter = self.root / 'scripts/run-local-ci.py'
        adapter.parent.mkdir()
        adapter.write_text('import json,sys\nfrom pathlib import Path\n'
                           'out=Path(sys.argv[sys.argv.index("--output")+1]); out.mkdir(parents=True,exist_ok=True)\n'
                           '(out/"summary.json").write_text(json.dumps({"completed":False,"steps":[]}))\n')
        del self.task['argv']
        self.task['evidence'] = []
        self.task['workflow'] = dict(path='workflow.yml', job='fixture')
        with mock.patch.object(gate.shutil, 'which', return_value=None):
            code, report = self.run_gate('--execute')
        self.assertEqual(code, 1)
        self.assertEqual(report['results'][0]['status'], 'failed')
        adapter.write_text(adapter.read_text().replace('"completed":False,"steps":[]',
                                                     '"completed":True,"steps":[{"status":"passed"}]'))
        with mock.patch.object(gate.shutil, 'which', return_value=None):
            code, report = self.run_gate('--execute', '--resume')
        self.assertEqual(code, 0)
        self.assertNotIn('reused', report['results'][0])

    @unittest.skipUnless(os.name == 'posix', 'POSIX process-group cleanup')
    def test_timeout_kills_descendants(self):
        survived = self.base / 'child-survived'
        self.task['timeout'] = 0.2
        self.task['argv'] = ['{python}', '-c',
                            'import subprocess,sys,time; '
                            'subprocess.Popen([sys.executable,"-c",'
                            '"import time,sys; from pathlib import Path; time.sleep(0.6); Path(sys.argv[1]).touch()",sys.argv[1]]); '
                            'time.sleep(30)', str(survived)]
        code, report = self.run_gate('--execute')
        self.assertEqual(code, 1)
        self.assertEqual(report['results'][0]['status'], 'timed_out')
        time.sleep(0.8)
        self.assertFalse(survived.exists(), 'timed-out descendant survived process-group cleanup')

    def test_submodule_worktree_change_affects_parent_identity(self):
        module = self.base / 'module'
        module.mkdir()
        subprocess.check_call(['git', 'init', '-q', str(module)])
        (module / 'lib.txt').write_text('v1')
        subprocess.check_call(['git', '-C', str(module), 'add', '.'])
        subprocess.check_call(['git', '-C', str(module), '-c', 'user.name=QA Fixture',
                               '-c', 'user.email=qa@example.invalid', '-c', 'commit.gpgsign=false',
                               'commit', '-qm', 'fixture'])
        self.git('-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', str(module), 'runtime')
        first = gate.source_state(self.root)
        (self.root / 'runtime/lib.txt').write_text('v2')
        second = gate.source_state(self.root)
        self.assertNotEqual(first, second)
        self.assertEqual(first['submodules']['runtime']['head'], second['submodules']['runtime']['head'])

    def test_selectors_cumulative_tiers_and_schema(self):
        self.config['tasks'].append(dict(self.task, id='fixture.heavy', tier=3))
        _, report = self.run_gate('--tier', '0')
        self.assertEqual(len(report['results']), 1)
        _, report = self.run_gate('--only', 'fixture.heavy')
        self.assertEqual(len(report['results']), 1)
        self.assertIn('fixture.heavy', report['results'][0]['id'])
        with self.assertRaises(SystemExit) as error:
            self.run_gate('--only', 'typo')
        self.assertEqual(error.exception.code, 2)
        self.task['argv'] = 'echo bad'
        with self.assertRaises(SystemExit):
            self.run_gate()

    def test_product_manifest_has_all_products_and_explicit_gaps(self):
        manifest = gate.load_manifest(ROOT / 'tests/release-gate/manifest.json')
        self.assertEqual(set(manifest['repositories']), {'ipad','runtime','cli','mac','linux','android','private'})
        rows = gate.matrix(manifest, set(manifest['repositories']), set(gate.HOSTS), set(gate.ENGINES), set(), 3)
        self.assertTrue(any(r['engine'] == 'kvm' for r in rows))
        self.assertTrue(any(r['engine'] == 'jit' for r in rows))
        for product in ('ipad', 'android'):
            self.assertTrue(any(r['task']['id'] == product + '.device' for r in rows))
        self.assertTrue(any(r['task']['id'] == 'android.device' and r['host'] == 'macos'
                            and r['engine'] == 'jit' for r in rows))
        self.assertFalse(json.loads((ROOT/'tests/release-gate/gvisor.json').read_text())['baseline_ready'])
        self.assertFalse(json.loads((ROOT/'tests/release-gate/performance.json').read_text())['baseline_ready'])


if __name__ == '__main__':
    unittest.main()
