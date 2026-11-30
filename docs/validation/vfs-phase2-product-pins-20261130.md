# VFS Phase 2 paired products — series 2026-11-30

Runtime `c26193160a1e82bfbb997fc9e52525e9e2eeb9dc`. Pair iPad/root, Mac, Linux and Android with this verified
hostfs implementation. [Build/type evidence](vfs-phase2-product-pins-20261130/checks.json)
covers FFI, Mac, Linux product, Android host-cost-app and iOS VFS device/simulator.
No app installation, physical device acceptance or publication. Phase-1 Swift
reader source is unchanged; reuse its 402-case/typecheck evidence. Dependency
lockfiles/package closure are unchanged; generated notices checks remain active.

[Four alternating cohorts, failures and costs](../../runtime/docs/validation/vfs-phase2-20261130.md):
M2 Apple 1.074x (3x missed), Linux 3.182x; four-worker 1.573x/4.461x.
Apple formal private read/pread misses remain recorded alongside non-reproducing
isolated controls. The first Linux cohort overlapped syscall diagnostics, retained
but fully excluded and replaced. TLS metadata caching may retain 16 FDs/root grants
per idle worker. Universal ctime-only ACL elision is not implemented.

Selective Phase-2 rollback is format neutral, retaining deferred ordinary disk
persistence, compatible readers and paired pins. Preserve unrelated CLI work and
external untracked files. Later Phase-3 preparation is not in these checked products.
