# Shared Runtime native regions — iPad pin, 2026-11-30

Runtime `9cfb2efd049fdae9792c2a41cb746ca92c3253b2` adds default-enabled native
JIT CFG regions, approximate cycle/exit budgets, grouped memory, indexed span
loans and path-lazy FP activation. Flags stay configurable for controlled
comparisons; negative results are recorded rather than disabling optimizations.

Linux native: 119 unit / 159 differential passes; Apple: 154 unchanged exact
backend differential passes and 10 environment cases. iOS AArch64 CPU check and
execution boundaries pass. The iPad CPU graph remains interpreter-only: no JIT
crate or executable allocator is added. UI and guest artifacts are unchanged;
the extraction provenance hash is retained.

[Runtime acceptance and raw receipts](../../runtime/docs/validation/jit-regions-20261130.md)
record correct gzip output, a small-input regression, modest large-input gain,
about 14MiB peak-RSS growth and the still-failing 1.30x gate. No phone/emulator/APK
operation occurs. The full goal continues through JIT Phase 4, interpreter,
thunk/Vulkan, Memory and VFS phases in the recorded order.
