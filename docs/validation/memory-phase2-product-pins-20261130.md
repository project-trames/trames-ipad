# Memory Phase 2 product pins — 2026-11-30

All products advance together to the shared Runtime's checked fixed-operand
fallbacks, bounded native fault-site probes, hashed small-window lookup and
sorted linker fixups. Ordinary guest stores gain no extra lock/counter/barrier.

Apple/Linux memory, interpreter and JIT suites pass, including 159 Linux native
JIT differential cases. Strict Clippy, both iOS SDKs, root FFI, Mac, Linux and
Android integration checks pass. Matched frozen Phase 1/2 measurements, partial
B2 target attainment, the remaining arbitrary-long-range scan and the measured
B3 regression are retained in [the Runtime receipt](../../runtime/docs/validation/memory-phase2-20261130.md).

Runtime: `4885490447a44fb71d5adf017ce1bdba9a720504`.
