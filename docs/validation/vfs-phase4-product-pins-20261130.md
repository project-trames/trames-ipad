# VFS Phase 4 paired products — series 2026-11-30

Runtime `f07850107c787d5e68cd2109ed6fdc86110dd532`. Pure Vfs implementation movement, seven modules, lib.rs
6847 -> 1718 lines. Full canonical-fragment identity verified; only 72
root-private -> parent-private exposure adjustments preserve original callers.
[Implementation and movement proof](../../runtime/docs/validation/vfs-phase4-20261130.md).

[Four-product and iOS build/type evidence](vfs-phase4-product-pins-20261130/checks.json)
covers iPad FFI, Mac, Linux product, Android host-cost-app and iOS VFS device/sim.
No app installation/device acceptance. No package closure/lockfile changes;
notices checks remain active. Unchanged Swift reader evidence is reused.
Clean VFS 1323 Apple / 1332 Linux (two original ignores), direct 410 each (one
ignore); strict lint and the recorded core-library boundary checks pass.
Actual Linux native-aarch64 JIT: 136 passed, four ignored. Apple has its existing
platform fallback; the zero-test JIT stub is not counted as native validation.

Four alternating frozen P3/P4 cohorts keep all small negatives, including Apple
M4 -3.6% and private stat -2.1%, Linux M1 -2.7%. Isolated Apple M4 control 1.042x
does not reproduce its negative; cause unproved. No algorithmic speedup or
process-RSS attribution to unchanged structures. Earlier VFS targets/misses,
ctime gap, 64KiB pool cost, format downgrade and explicit-flush limitations
remain in their original receipts. Phase-3 intermittent Linux EBUSY is retained
and does not reproduce in this phase's clean full suite.

Rollback moves methods back only, preserving Phase-1 deferred persistence and
compatible readers. [All phase/track status](next-round-acceleration-20261130.md).
Memory 2A preparation is separate and was never linked into these checked products.
