# Cooperative budget Runtime pin — 2026-11-29

Pin Runtime `b1c79a2f1dfaa3e23600b6705fcfaf7dc1b92689`. Optional native JIT diagnostics now default off;
Android environment flags select the cooperative policy and probes opt in to
counters explicitly. The iPad normal CPU dependency graph still excludes JIT
code generation and its executable cache. Shared worker polling uses 65,536
credits; precise quotas, refunds and cancellation pass targeted interpreter
conformance. Apple default differential tests pass 154/154; strict common/JIT
Clippy and the iOS CPU cross-check pass. No IPA or device operation occurs.

[Runtime acceptance](../../runtime/docs/validation/jit-cooperative-budget-20261129.md)
records Linux 102 unit passes (4 existing explicit manual audits ignored), 159
differential passes, Android JIT/Core checks, config and scheduling tests. Gzip
is 43.46%/46.74% faster than the previous paired Runtime, at 3.117x/3.009x Linux
native. Diagnostic counters add about 5.9%. The full memory budget remains
unaccepted (4 pass, 8 fail); regions/shared-page loans are next, then all
interpreter and thunk/Vulkan phases retained in the ordered goal.
