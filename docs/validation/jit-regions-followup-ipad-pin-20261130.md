# Shared Runtime Phase 3 follow-up — iPad pin, 2026-11-30

Runtime ba12cce78c2b016b8a8d2fb76a0de9c43408e925 adds hot-head promotion, read-only region
compilation without Data TLB invalidation, compact same-direction group streams,
cross-BB/shifted index bounds, cyclic native-chain span admission and slice-local
loan reuse, original-pointer bindings and four owned fixed exits. No new flags.

Linux native: 133 unit / 159 differential passes. Strict Clippy and Android
native/Core checks pass; unchanged Apple 154 differential results and iOS CPU
checks are reused. The iPad graph remains interpreter-only; guest artifacts and
UI are unchanged. The extraction provenance hash is retained.

Matched gzip improves about 1.3% / 2.8% against the initial Phase 3 cohort, but
remains 3.21x / 2.81x native. Peak RSS falls by 6.74 MiB. The complete 1.30x
memory gate is still 4 pass / 8 fail. Negative admission experiments are retained;
optimizations stay enabled. No device/APK/emulator operations occur.

[Runtime acceptance and receipts](../../runtime/docs/validation/jit-regions-followup-20261130.md)
record the remaining costs. JIT Phase 4 and all later ordered rounds remain open.
