#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""SIGKILL after guest fsync, reopen the same owned store and check exact SHA-256."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import time

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--runner', type=Path, required=True)
p.add_argument('--fixture', type=Path, required=True)
p.add_argument('--rootfs', type=Path, required=True)
p.add_argument('--backend', choices=['interpreter', 'hvf'], required=True)
p.add_argument('--output', type=Path, required=True)
a = p.parse_args()
out = a.output.resolve(); out.mkdir(parents=True, exist_ok=False)
store = out / 'store'
sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
report = dict(passed=False, backend=a.backend, fixture_sha256=sha(a.fixture), runner_sha256=sha(a.runner))
base = [str(a.runner.resolve()), '--storage', str(store), '--cpus', '2', '--network', 'off']
if a.backend == 'hvf': base += ['--no-windows', '--no-pty', '--timeout', '180']
prepare = base + ['--rootfs', str(a.rootfs.resolve()), '--exec-file', '/qa-crash-helper=' + str(a.fixture.resolve())]
if a.backend == 'interpreter': prepare += ['--guest']
prepare += ['/qa-crash-helper', 'prepare', '/qa-crash']
process = None
try:
    with (out / 'prepare.stderr').open('wb') as stderr:
        process = subprocess.Popen(prepare, stdout=subprocess.PIPE, stderr=stderr, stdin=subprocess.DEVNULL,
                                   start_new_session=True, bufsize=0)
        stream = selectors.DefaultSelector(); stream.register(process.stdout, selectors.EVENT_READ)
        data = bytearray(); deadline = time.monotonic() + 180
        while b'DURABLE_CHECKPOINT_READY\n' not in data.replace(b'\r', b''):
            if time.monotonic() > deadline or process.poll() is not None:
                raise RuntimeError('checkpoint not acknowledged; see prepare stderr')
            for key, _ in stream.select(1):
                chunk = os.read(key.fd, 65536)
                if not chunk: raise RuntimeError('guest exited before durable checkpoint')
                data.extend(chunk)
        stream.close(); (out / 'prepare.stdout').write_bytes(data)
        report['checkpoint_acknowledged'] = True
        os.killpg(process.pid, signal.SIGKILL); process.wait()
        report['killed_exit_code'] = process.returncode
    verify = base + (['--guest'] if a.backend == 'interpreter' else []) + ['/qa-crash-helper', 'verify', '/qa-crash']
    result = subprocess.run(verify, capture_output=True, timeout=180)
    (out / 'verify.stdout').write_bytes(result.stdout); (out / 'verify.stderr').write_bytes(result.stderr)
    if result.returncode or b'CRASH_RECOVERY_OK files=24 bytes=98304' not in result.stdout:
        raise RuntimeError('replayed guest verification failed')
    report['file_sha256'] = {}
    offset = 0
    for file in range(24):
        actual = out / ('file-%02d' % file)
        marker = ('CHECKPOINT_FILE %02d 4096\n' % file).encode()
        begin = result.stdout.index(marker, offset) + len(marker)
        payload = result.stdout[begin:begin+4096]
        actual.write_bytes(payload)
        offset = begin + 4096
        expected = bytes((((file * 17 + i * 13) ^ 0xc3) & 255) for i in range(4096))
        expected_sha = hashlib.sha256(expected).hexdigest()
        if sha(actual) != expected_sha: raise RuntimeError('independent SHA-256 mismatch: ' + str(file))
        report['file_sha256'][str(file)] = expected_sha
    report['passed'] = True
finally:
    if process is not None and process.poll() is None:
        os.killpg(process.pid, signal.SIGKILL); process.wait()
    (out / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
