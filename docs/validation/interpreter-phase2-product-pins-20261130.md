# Compact interpreter traces: paired products — 2026-11-30

Runtime `58659fb6` delivers interpreter Phase 2; its
[receipt](../../runtime/docs/validation/interpreter-compact-traces-20261130.md)
records exact/cooperative behavior, passing tests, speedups and outstanding
memory/code-size goals. This update pairs the same Runtime across iPad, Mac,
Linux and Android.

iPad manifest loading and Android execution options pass the default-on
`interpreter_cooperative` flag. Direct budgets, finite limits, steps and perf
pacing remain exact. Locked iPad FFI and Mac product checks pass; the Linux
AArch64 release product check passes. The Android interpreter host harness builds
and executes the final matched gzip cohort; shared Android native JIT and iOS
interpreter target checks cover the changed CPU interface. No device install or
public release is claimed.

[Build evidence](interpreter-phase2-product-pins-20261130/checks.json) retains
logs and hashes. The unrelated iPad CLI checkout remains untouched. The full
ordered optimization task continues with interpreter Phase 3.
