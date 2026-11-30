# Interpreter data TLB: paired products — 2026-11-30

Runtime `95e25657` delivers interpreter Phase 1; its
[receipt](../../runtime/docs/validation/interpreter-data-tlb-20261130.md) records
the functional checks, gains and regressions. This product update pairs that
exact Runtime identity across iPad, Mac, Linux and Android.

iPad manifest loading and Android execution options now pass the default-on
`interpreter_data_tlb` environment flag. Mac and Linux use the same shared default
without additional option literals. iPad `trames-core` and Mac `trames-mac`
locked checks pass; the Linux AArch64 release `trames-linux-app` locked check
passes. The Android interpreter-only release host harness builds and executes
the matched gzip cohort. No device install or public release is claimed.

[Build evidence](interpreter-phase1-product-pins-20261130/checks.json) contains
compressed logs and hashes. The unrelated iPad CLI checkout remains untouched.
Subsequent interpreter, thunk/Vulkan, Memory and VFS phases remain open.
