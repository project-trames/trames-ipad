# SPDX-License-Identifier: GPL-3.0-or-later
"""Reuse only successful host checks when editing later Linux CI steps."""
import json
import os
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


def prefix(text):
    # Ignore only the evidence lookup and its gates, including on first use.
    body, boundary, _ = text.partition('      - name: Execute ARM64 compute,')
    if not boundary:
        raise ValueError('unknown host check boundary')
    lookup = """      - id: host_checks
        if: github.event_name == 'push' && github.ref == 'refs/heads/main' && github.run_attempt == 1
        shell: bash
        env:
          GH_TOKEN: ${{ github.token }}
        run: python3 .github/reuse-linux-host.py
"""
    body = body.replace(lookup, "", 1)
    return body.replace(GATE, '')


def passed(job):
    return job['name'] == 'runtime' and job['status'] == 'completed' and all(
        [s['conclusion'] for s in job['steps'] if s['name'] == name] == ['success']
        for name in CHECKS)


def find():
    repo = os.environ['GITHUB_REPOSITORY']

    def api(path):
        return json.loads(command('gh', 'api', 'repos/' + repo + '/actions/' + path))

    current = prefix(Path(WORKFLOW).read_text())
    runs = api('workflows/linux.yml/runs?branch=main&event=push&status=completed&per_page=5')
    for run in runs['workflow_runs']:
        if run['path'] != WORKFLOW or run['head_repository']['full_name'] != repo:
            continue
        sha = run['head_sha']
        if subprocess.call(['git', 'merge-base', '--is-ancestor', sha, 'HEAD']):
            continue
        changed = command('git', 'diff', '--name-only', sha, 'HEAD').splitlines()
        if set(changed) - {WORKFLOW, '.github/workflows/ios.yml', '.github/reuse-linux-host.py'}:
            continue
        if prefix(command('git', 'show', sha + ':' + WORKFLOW)) != current:
            continue
        for job in api(f"runs/{run['id']}/jobs?per_page=100")['jobs']:
            if passed(job):
                return job['html_url']


if __name__ == '__main__':
    try:
        proof = find()
    except Exception as error:
        print('Running host checks because evidence is unavailable:', error)
    else:
        if proof:
            print('Verified unchanged Linux host checks:', proof)
            with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
                print('reused=true', file=output)
