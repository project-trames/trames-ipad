#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""QEMU_AARCH64 adapter for m6 ELF checks from macOS to the existing Linux VM.

Only accepts the m6 '-L SYSROOT ELF' protocol. The unmodified guest-produced ELF
is copied by SHA-256 into the existing shared output and executed by pinned QEMU.
"""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) != 4 or sys.argv[1] != '-L':
    raise SystemExit('remote m6 oracle requires exactly -L SYSROOT ELF')
binary = Path(sys.argv[3]).resolve()
payload = binary.read_bytes()
if payload[:4] != b'\x7fELF' or int.from_bytes(payload[18:20], 'little') != 183:
    raise SystemExit('oracle input is not the original AArch64 ELF')
sha = hashlib.sha256(payload).hexdigest()
directory = Path(os.getenv('TRAMES_ORACLE_SHARED_HOST', str(ROOT / 'target/local-ci/io/oracle-inputs'))).resolve()
directory.mkdir(parents=True, exist_ok=True)
target = directory / (sha + '.elf')
if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() != sha:
    raise SystemExit('shared oracle ELF changed')
if not target.exists():
    target.write_bytes(payload)
    target.chmod(0o700)
remote_file = os.getenv('TRAMES_ORACLE_SHARED_GUEST', '/mnt/trames-output/oracle-inputs') + '/' + target.name
qemu = os.getenv('TRAMES_ORACLE_QEMU', '/home/main.guest/trames-ci/target/qemu-oracle/bin/qemu-aarch64')
sysroot = os.getenv('TRAMES_ORACLE_SYSROOT', '/home/main.guest/trames-ci/target/alpine-build/rootfs')
command = [qemu, '-cpu', 'max', '-L', sysroot, remote_file]
result = subprocess.run(['ssh', '-F', os.getenv('TRAMES_ORACLE_SSH_CONFIG', str(ROOT / 'target/local-ci/lima/linux/ssh.config')),
                         '-o', 'ControlMaster=no', '-o', 'ControlPath=none', os.getenv('TRAMES_ORACLE_HOST', 'lima-linux'),
                         shlex.join(command)], capture_output=True, timeout=25)
(directory / (sha + '.json')).write_text(json.dumps(dict(
    elf_sha256=sha, original_host_elf=str(binary), remote_argv=command,
    adapter_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    exit_code=result.returncode, stdout_sha256=hashlib.sha256(result.stdout).hexdigest(),
    stderr_sha256=hashlib.sha256(result.stderr).hexdigest()), indent=2) + '\n')
sys.stdout.buffer.write(result.stdout)
sys.stderr.buffer.write(result.stderr)
raise SystemExit(result.returncode)
