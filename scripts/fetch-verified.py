#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Publish only verified source archives, including when a mirror is needed."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile


def fetch(archive, expected, bases):
    def verified(path):
        return hashlib.sha256(path.read_bytes()).hexdigest() == expected

    archive.parent.mkdir(parents=True, exist_ok=True)
    if archive.is_file() and verified(archive):
        return
    with tempfile.TemporaryDirectory(dir=archive.parent) as directory:
        partial = Path(directory) / archive.name
        for base in bases:
            result = subprocess.run(['curl', '--fail', '--location', '--silent', '--show-error',
                                     '--connect-timeout', '20', '--max-time', '180',
                                     '--output', str(partial), base + archive.name])
            if result.returncode == 0 and verified(partial):
                partial.replace(archive)
                return
    raise SystemExit(f'Could not download a verified {archive.name}')


if __name__ == '__main__':
    fetch(Path(sys.argv[1]), sys.argv[2], sys.argv[3:])
