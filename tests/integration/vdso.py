#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the original vDSO ABI probe with a prepared Debian loader and libc."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
PASS = 'PASS vDSO versioned exports'
EXEC = 'PASS vDSO exec retains monotonic and boottime epochs'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runner', type=Path, required=True)
    parser.add_argument('--probe', type=Path, required=True)
    parser.add_argument('--inputs', type=Path, default=ROOT / 'target/glibc-hybrid')
    parser.add_argument('--backend', choices=('interpreter', 'software-jit', 'kvm'), default='interpreter')
    parser.add_argument('--expect-fast', action='store_true', help='require KVM clock/random fast paths and count their syscall fallbacks')
    parser.add_argument('--cpus', type=int, nargs='+', default=[1, 4])
    parser.add_argument('--transport', choices=('smccc', 'mmio'), nargs='+', default=['smccc', 'mmio'])
    parser.add_argument('--stages', choices=('abi', 'signals', 'fork-signals', 'libc-random'), nargs='+', default=['abi', 'signals', 'fork-signals', 'libc-random'])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.cpus or any(n < 1 or n > 32 for n in args.cpus) or len(set(args.cpus)) != len(args.cpus):
        parser.error('distinct CPU counts from 1 to 32 required')
    args.output.mkdir(parents=True, exist_ok=False)
    sdk = args.inputs / ('sysroot' if (args.inputs / 'sysroot').exists() else 'binary')
    lib = '/usr/lib/aarch64-linux-gnu'
    files = {lib + '/' + name: (sdk / lib[1:] / name).resolve()
             for name in ['libc.so.6', 'ld-linux-aarch64.so.1']}
    files['/vdso-probe'] = args.probe.resolve()
    runner = args.runner.resolve()
    inputs = {str(p): digest(p) for p in [runner, *files.values(), Path(__file__), ROOT / 'tests/fixtures/vdso.c']}
    result = dict(backend=args.backend, inputs=inputs, cases=[])
    software = args.backend != 'kvm'
    if not software:
        rootfs = args.output / 'rootfs'
        for guest, host in files.items():
            target = rootfs / guest[1:]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(host, target)
    for transport in (['software'] if software else args.transport):
        for cpus in args.cpus:
            for stage in args.stages:
                folder = args.output / f'{transport}-{cpus}-{stage}'
                folder.mkdir()
                env = dict(os.environ)
                if software:
                    command = [str(runner), '--storage', str(folder / 'store'), '--cpus', str(cpus),
                               '--metrics', '--trace-syscalls', '--max-instructions', '4000000000',
                               '--env', 'LD_LIBRARY_PATH=' + lib]
                    for guest, host in files.items():
                        command += ['--exec-file', guest + '=' + str(host)]
                    command += ['--guest', lib + '/ld-linux-aarch64.so.1', '/vdso-probe', '--trames' if stage == 'abi' else '--' + stage]
                else:
                    env['TRAMES_KVM_TRANSPORT'] = transport
                    command = [str(runner), 'run', *(['--trace-syscalls'] if args.expect_fast and stage in ('abi', 'libc-random') else []), '--rootfs', str(rootfs), '--store', str(folder / 'store'),
                               '--cpus', str(cpus), '--timeout-ms', '30000', '--',
                               lib + '/ld-linux-aarch64.so.1', '--library-path', lib, '/vdso-probe', '--trames' if stage == 'abi' else '--' + stage]
                began = time.monotonic()
                with (folder / 'stdout').open('wb') as stdout, (folder / 'stderr').open('wb') as stderr:
                    try:
                        done = subprocess.run(command, env=env, stdout=stdout, stderr=stderr, timeout=40)
                        code = done.returncode
                    except subprocess.TimeoutExpired:
                        code = 'timeout'
                output = (folder / 'stdout').read_text(errors='replace')
                error = (folder / 'stderr').read_text(errors='replace')
                row = dict(stage=stage, transport=transport, cpus=cpus, exit_code=code, seconds=time.monotonic()-began,
                           argv=command, passed=code == 0 and PASS in output and EXEC in output,
                           logs={name: digest(folder / name) for name in ['stdout', 'stderr']})
                if stage in ('signals', 'fork-signals'):
                    row['passed'] &= 'PASS vDSO same-state signal reentry' in output
                    if stage == 'fork-signals':
                        row['passed'] &= 'PASS vDSO child resumed inside random after signal fork' in output
                if stage == 'libc-random':
                    row['passed'] &= 'PASS glibc getrandom public API, per-thread states and fork' in output
                if (software or args.expect_fast) and stage in ('abi', 'libc-random') and row['passed']:
                    # Over 100 direct requests, or 300+ through glibc with
                    # per-thread allocation, must actually use the new cache.
                    random = len(re.findall(r'syscall 278\(.* = (?!suspended)[^\n]+', error))
                    timeval = len(re.findall(r'syscall 169\(.* = (?!suspended)[^\n]+', error))
                    row['kernel_random_calls'] = random
                    row['kernel_gettimeofday_calls'] = timeval
                    row['passed'] = 0 < random < (30 if stage == 'abi' else 60) and timeval < 3
                result['cases'].append(row)
                result['passed'] = all(r['passed'] for r in result['cases'])
                (args.output / 'results.json').write_text(json.dumps(result, indent=2) + '\n')
                print(transport, cpus, stage, 'PASS' if row['passed'] else 'FAIL', flush=True)
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
