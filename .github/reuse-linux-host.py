# SPDX-License-Identifier: GPL-3.0-or-later
"""Reuse only successful host checks when editing later Linux CI steps."""
import json
import os
import re
from pathlib import Path
import subprocess

WORKFLOW = '.github/workflows/linux.yml'
GATE = "        if: steps.host_checks.outputs.reused != 'true'\n"
CHECKS = (
    'Run cargo clippy --workspace --all-targets --all-features --locked -- -D warnings',
    'Run cargo test --workspace --all-features --locked',
    'Test the pinned common runtime workspace',
    'Check region and task signal races with fully instrumented Rust standard library',
    'Check original-source native allocator C with address and undefined behavior sanitizers',
)


def command(*args):
    return subprocess.check_output(args, text=True, timeout=30)


def prefix(text, differential=False):
    # Compare the actual host job and global setup, not independent ARM workers.
    start, arm, rest = text.partition('\n  arm64-kernel:\n')
    _, runtime, body = rest.partition('\n  runtime:\n')
    boundary = ('      - name: Compare actual musl CPU fault handlers' if differential
                else '      - name: Execute ARM64 compute,')
    if not arm or not runtime or boundary not in body:
        raise ValueError('unknown check boundary')
    body = start + runtime + body.split(boundary, 1)[0]
    body = re.sub(r'^    timeout-minutes: [0-9]+$', '', body, flags=re.M)
    lookup = """      - id: host_checks
        if: github.event_name == 'push' && github.ref == 'refs/heads/main' && github.run_attempt == 1
        shell: bash
        env:
          GH_TOKEN: ${{ github.token }}
        run: python3 .github/reuse-linux-host.py
"""
    body = body.replace(lookup, "", 1)
    return body.replace(GATE, '').replace(GATE.replace('reused', 'differential'), '')


def passed(job, checks=CHECKS):
    return job['name'] == 'runtime' and job['status'] == 'completed' and all(
        [s['conclusion'] for s in job['steps'] if s['name'] == name] == ['success']
        for name in checks)


def find():
    repo = os.environ['GITHUB_REPOSITORY']

    def api(path):
        return json.loads(command('gh', 'api', 'repos/' + repo + '/actions/' + path))

    text = Path(WORKFLOW).read_text()
    current = prefix(text)
    differential = prefix(text, True)
    cases = re.findall(r'^      - run: (python3 tests/differential/[a-z0-9_]+\.py)$', differential, re.M)
    if len(cases) != text.count(GATE.replace('reused', 'differential')):
        raise ValueError('unexpected differential test command')
    results = {}
    runs = api('workflows/linux.yml/runs?branch=main&event=push&status=completed&per_page=5')
    for run in runs['workflow_runs']:
        if run['path'] != WORKFLOW or run['head_repository']['full_name'] != repo:
            continue
        sha = run['head_sha']
        if subprocess.call(['git', 'merge-base', '--is-ancestor', sha, 'HEAD']):
            continue
        changed = command('git', 'diff', '--name-only', sha, 'HEAD').splitlines()
        if any(not path.startswith(('apps/ios/', 'docs/')) and path not in
               {WORKFLOW, '.github/workflows/ios.yml', '.github/reuse-linux-host.py'}
               for path in changed):
            continue
        old = command('git', 'show', sha + ':' + WORKFLOW)
        if prefix(old) != current:
            continue
        for job in api(f"runs/{run['id']}/jobs?per_page=100")['jobs']:
            if passed(job):
                results['reused'] = job['html_url']
            if cases and prefix(old, True) == differential and passed(job, ['Run ' + c for c in cases]):
                results['differential'] = job['html_url']
            if len(results) == 2:
                return results
    return results


if __name__ == '__main__':
    try:
        proof = find()
    except Exception as error:
        print('Running host checks because evidence is unavailable:', error)
    else:
        if proof:
            print('Verified unchanged Linux checks:', proof)
            with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
                for key in proof:
                    print(f'{key}=true', file=output)
