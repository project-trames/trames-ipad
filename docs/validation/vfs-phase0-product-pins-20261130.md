# VFS Phase 0 product pins — 2026-11-30

iPad, Mac, Linux and Android pair Runtime
`5dbe21a9a6ec908e9eff39d8bc686b541e5e0475`.

The delivered Runtime delta contains only the manual `vfs-hot-bench` example,
its Cargo example registration (requiring the existing hostfs feature), the
execution ledger and baseline receipts. Production source, feature definitions
and dependency graph are unchanged. Future Phase-1 worktree edits are excluded
from this commit and all four paired pins.

New benchmark release builds and strict example Clippy pass on Apple/Linux.
Unchanged production product/iOS checks are reused from
[Memory Phase 5](memory-phase5-product-pins-20261130.md); this is not a claim
that new applications were rebuilt, installed or released.

[VFS baseline](../../runtime/docs/validation/vfs-phase0-20261130.md) records
1310 Apple / 1318 Linux library passes, setup-failure retries, four-process
M1–M5 data, separate allocation diagnostics and frozen source/ELF identities.
[The six-track index](next-round-acceleration-20261130.md) separates baseline
delivery from the unimplemented durability/performance requirements.

The unrelated CLI gitlink and external `.DS_Store` files remain untouched.
