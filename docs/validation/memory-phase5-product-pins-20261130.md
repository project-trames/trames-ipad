# Memory Phase 5 product pins — 2026-11-30

iPad, Mac, Linux and Android advance together to Runtime
`2d81ac5f301ed93d45c20df1745e0889d8a144c9` on their respective `main` lines.
The final memory phase splits hot access, cold commit, hardware exports and tests;
161 audited function bodies match Phase 4 after formatting normalization.

Apple/Linux memory/interpreter/JIT/accel suites and strict Clippy pass. Product
checks cover root FFI, Mac, Linux, Android, plus explicit iOS device/simulator
CPU/memory targets. The five compressed build logs and hashes are in
[checks.json](memory-phase5-product-pins-20261130/checks.json). These are build
checks, without an app installation or public release claim.

The [final Runtime receipt](../../runtime/docs/validation/memory-phase5-20261130.md)
archives incremental and fresh cumulative Phase-0/5 results. B2 Guarded/Exclusive
reach the target; ReadOnly, final B3/B4 and full signal-recovery delay do not.
All original fixed-work and physical-reclaim assertions pass. Existing Phase-4
TSan and Phase-3 worker results are reused for unchanged protocols.

The [round summary](acceleration-round-summary-20261130.md) lists every phase,
configuration/code rollback, measured regression, overhead and unimplemented
requirement. Owner scope ends after memory and documentation; **VFS Phase 0–4
remain for the next round**, including the all-layer deferred-flush correction.

Unrelated CLI working-tree state and external Mac `.DS_Store` are preserved.
