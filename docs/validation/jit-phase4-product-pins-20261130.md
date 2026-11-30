# Shared RAM JIT: paired product pins — 2026-11-30

Runtime `cc7a3203` contains the Phase 4 implementation and its
[functional/performance receipt](../../runtime/docs/validation/jit-shared-pages-20261130.md).

- iPad pin: `5a39e17a`; `cargo check --locked -p trames-core` passes.
- Mac pin: `56f5599`; `cargo check --locked -p trames-mac` passes.
- Android pin and environment-flag wiring: `39d250c`; the Linux-hosted product
  release example compiles and executes the matched gzip cohort. The Android
  AArch64 Runtime check passes; no phone/emulator build or install is claimed.
- Linux pin: `80ec297`; `cargo check --release -p trames-linux-app` passes on
  AArch64 Linux. Its previous Runtime pin predated `trames-native`'s `cc` build
  dependency, so the paired lockfile adds precisely that existing dependency;
  dependency resolution used the offline package cache. CLI uses its unchanged
  pinned source.

[Product check logs and hashes](jit-phase4-product-pins-20261130/checks.json)
retain the paired build evidence. The unrelated local iPad CLI pin remains
untouched. The full 1.30x JIT objective and subsequent interpreter, thunk/Vulkan,
Memory and VFS phases remain open.
