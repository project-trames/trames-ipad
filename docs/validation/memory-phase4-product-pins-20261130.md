# Memory Phase 4 product pins — 2026-11-30

All products advance together to observed-region version publication, exact raw
batch write masks and cacheline-separated CPU metadata. Host flag
TRAMES_MEMORY_LAZY_VERSIONS defaults on. Existing backing/hardware/code/monitor
observers keep their required version protocol.

Apple/Linux memory, interpreter/native JIT, strict/default Clippy, TSan 86/96,
option combinations and product/iOS checks pass. Initial contention regression,
its layout investigation, final gains and unmet original 3–6x objective are
recorded in [the Runtime receipt](../../runtime/docs/validation/memory-phase4-20261130.md).

Runtime: `95183a027d58624cf24feaef2a3569f76d0f597b`.
