# Interpreter fusion: paired products — 2026-11-30

All four products pair Runtime `d4f5faf7`. The [Runtime receipt](../../runtime/docs/validation/interpreter-fusion-20261130.md)
contains Phase 4 and fresh whole-interpreter four-cycle comparison with the
pre-plan baseline. Overall gzip gains are 3.561x/3.568x, CoreMark 2.407x,
fixed memory 7.348x, Vim 1.207x, Python 1.184x, GCC 1.075x and sustained
SMP 1.217x. The full native-ratio and cumulative text-size aims remain unmet.

iPad manifest loading and Android execution options wire default-on
`interpreter_fusion`. Locked iPad FFI/Mac and Linux AArch64 release product checks
pass. The Android host harness completes both matched gzip cohorts; iOS/Android
checks cover the shared interface. The final test-only alias/mode-switch case
reuses unchanged production ELFs, while its seven fusion cases and strict Clippy
pass on both hosts. Earlier unchanged worker quota/perf integration is reused.

The portable application benchmark records unavailable cgroup v2 quota as null
with /proc/self/cgroup; its workload/timing/output checks are unchanged.
[Build evidence](interpreter-phase4-product-pins-20261130/checks.json) retains logs
and hashes. No device install or public release is claimed. The unrelated CLI
checkout is preserved. The ordered task continues with thunk/Vulkan Phase 0.
