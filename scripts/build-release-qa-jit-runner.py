#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compose the unchanged product CLI with the shared software CPU for QA.

Generated host harness only: no guest binaries or product sources are patched.
Uses an existing target directory; no extra Cargo cache is created by default.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--target-dir', type=Path, required=True)
    a = p.parse_args()
    if platform.system() != 'Linux' or platform.machine() != 'aarch64':
        p.error('native software JIT acceptance requires Linux AArch64')
    if shutil.disk_usage(a.target_dir.resolve()).free < 20 * 1024**3:
        p.error('fewer than 20 GiB free; clean inactive compiler caches first')
    root = a.root.resolve()
    output = a.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    source_path = root / 'crates/trames-cli/src/main.rs'
    android_policy = root / 'crates/trames-ffi/src/android_boot.rs'
    source = source_path.read_text()
    changes = {
        'use trames_core::{Runtime, DEFAULT_INSTRUCTION_LIMIT};':
            'mod android_boot;\n'
            'use trames_core::DEFAULT_INSTRUCTION_LIMIT;\n'
            'type Runtime = trames_session::Runtime<trames_jit_v2::Cpu>;',
        # Share the embedding's slow-device policy only for Android boots.
        # The helper preserves explicit image settings and guest time.
        '        trames_distro::android::prepare(&mut vfs)?;':
            '        trames_distro::android::prepare(&mut vfs)?;\n'
            '        android_boot::interpreter_timeouts(&mut vfs)?;',
        '    let backend = "cached";': '    let backend = "jit";',
        'fn run() -> Result<u8, Box<dyn std::error::Error>> {':
            'fn run() -> Result<u8, Box<dyn std::error::Error>> {\n'
            '    assert!(trames_jit_v2::NATIVE_COMPILED, "native JIT unavailable");',
        '    runtime.linux.trace = trace;': '''    runtime.linux.trace = trace;
    if env::var_os("TRAMES_QA_JIT_DISABLE").is_some() {
        return Err("TRAMES_QA_JIT_DISABLE was removed with the old JIT".into());
    }''',
    }
    for before, after in changes.items():
        if source.count(before) != 1:
            raise ValueError('CLI composition point changed: ' + before)
        source = source.replace(before, after)
    (output / 'src').mkdir()
    (output / 'src/main.rs').write_text(source)
    shutil.copyfile(android_policy, output / 'src/android_boot.rs')
    dependencies = {
        'trames-cli-common': root / 'cli',
        'trames-core': root / 'crates/trames-core',
        **{name: root / 'runtime/crates' / name for name in (
            'trames-net', 'trames-elf', 'trames-linux', 'trames-vfs',
            'trames-distro', 'trames-session', 'trames-jit-v2', 'trames-engine')},
    }
    # The shared frontend package lives below its standalone workspace.
    dependencies['trames-cli-common'] = root / 'cli/crates/trames-cli-common'
    serde = re.search(r'name = "serde_json"\nversion = "([^"]+)"', (root / 'Cargo.lock').read_text())[1]
    manifest = '[workspace]\n[package]\nname="trames-qa-jit-run"\nversion="0.0.0"\nedition="2021"\n[dependencies]\n'
    for name, path in dependencies.items():
        manifest += name + ' = { path = ' + json.dumps(str(path))
        if name == 'trames-jit-v2':
            manifest += ', features = ["native-aarch64"]'
        manifest += ' }\n'
    manifest += 'serde_json = "=' + serde + '"\n[profile.release]\ndebug=0\nlto="thin"\n'
    wayland = json.dumps(str(root / 'runtime/vendor/wayland-backend'))
    manifest += f'[patch.crates-io]\nwayland-backend = {{ path = {wayland} }}\n'
    (output / 'Cargo.toml').write_text(manifest)
    shutil.copyfile(root/'rust-toolchain.toml', output/'rust-toolchain.toml')
    shutil.copyfile(root/'Cargo.lock', output/'Cargo.lock')
    env = dict(os.environ, CARGO_BUILD_JOBS='2', CARGO_INCREMENTAL='0', CARGO_TARGET_DIR=str(a.target_dir.resolve()))
    # Resolve only the new host composition, retaining the product's locked
    # transitive versions. generate-lockfile would refresh every dependency.
    with (output/'metadata.json').open('w') as metadata:
        subprocess.run(['cargo', 'metadata', '--offline', '--format-version', '1'], cwd=output, env=env, stdout=metadata, check=True)
    subprocess.run(['cargo', 'build', '--release', '--locked', '--offline'], cwd=output, env=env, check=True)
    binary = a.target_dir.resolve() / 'release/trames-qa-jit-run'
    sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    receipt = dict(source_cli_sha256=sha(source_path), generated_cli_sha256=sha(output/'src/main.rs'),
                   android_boot_sha256=sha(output/'src/android_boot.rs'),
                   transformations=changes, runner=str(binary), runner_sha256=sha(binary),
                   cargo_lock_sha256=sha(output/'Cargo.lock'), executor='software-jit', native_feature=True)
    (output / 'build.json').write_text(json.dumps(receipt, indent=2)+'\n')
    print(binary)


if __name__ == '__main__':
    main()
