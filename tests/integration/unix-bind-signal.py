#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Caught signals must not interrupt internal Unix bind filesystem waits."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT/'tests/fixtures/bin/unix-bind-signal'
RUNNER = os.environ.get('TRAMES_RUNNER', str(ROOT/'target/release/trames-run'))


def check(argv):
    result = subprocess.run(list(map(str, argv)), capture_output=True, timeout=60)
    assert result.returncode == 0, (argv, result.returncode, result.stdout, result.stderr)
    output = re.fullmatch(rb'unix-bind-signal binds=400 signals=([0-9]+) eintr=0\n', result.stdout)
    assert output and int(output[1]) > 0, result.stdout


check([os.environ.get('QEMU_AARCH64', 'qemu-aarch64'), '-cpu', 'max', FIXTURE])
with tempfile.TemporaryDirectory(prefix='trames-bind-signal-') as directory:
    for cpus in (1, 4):
        check([RUNNER, '--storage', Path(directory)/str(cpus), '--cpus', cpus,
               '--max-instructions', '1000000000', FIXTURE])
        print(f'{cpus}-CPU persistent Unix bind: 400 publications under caught signals, no EINTR', flush=True)
