#!/usr/bin/env python3
"""Prepare an isolated harness against one product's exact backend/runtime.

Reuse the product Cargo target directory; build outside timing, freeze the
executable, then run each lane in alternating order. Sample zero is warm-up.
"""
import argparse
import json
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument('--product', type=Path, required=True)
p.add_argument('--output', type=Path, required=True)
p.add_argument('--backend', choices=['hvf', 'kvm'], required=True)
p.add_argument('--vulkan', type=Path, help='optional isolated Vulkan baseline crate')
a = p.parse_args()
a.product = a.product.resolve()
a.output.mkdir(parents=True, exist_ok=True)
backend = 'trames-' + a.backend
backend_dir = a.product / 'crates' / backend
if not (backend_dir / 'Cargo.toml').is_file():
    backend_dir = a.product / 'runtime/crates' / backend
deps = {backend: backend_dir}
for name in ['engine', 'execution', 'memory', 'accel', 'vulkan']:
    deps['trames-' + name] = a.product / 'runtime/crates' / ('trames-' + name)
if a.vulkan:
    deps['trames-vulkan'] = a.vulkan.resolve()
manifest = '''[package]
name = "trames-hardware-boundary"
version = "0.1.0"
edition = "2021"
[workspace]
[[bin]]
name = "hardware-boundary"
path = "main.rs"
[profile.release]
lto = "thin"
overflow-checks = false
[dependencies]
'''
manifest += ''.join(f'{name} = {{ path = {json.dumps(str(path))} }}\n' for name, path in deps.items())
wayland = json.dumps(str(a.product / 'runtime/vendor/wayland-backend'))
manifest += f'[patch.crates-io]\nwayland-backend = {{ path = {wayland} }}\n'
(a.output / 'Cargo.toml').write_text(manifest)
(a.output / 'main.rs').write_bytes(Path(__file__).with_suffix('.rs').read_bytes())
