# Shared Runtime JIT Phase 1 pin — 2026-11-29

Runtime `336f85dd` supplies the validated persistent Session, bias TLB, dual
conditional links, IBTC and lazy native FP scopes. Android is paired at
`07f5cf1`. Full implementation, matched performance samples and platform
validation are recorded in [Runtime acceptance](../../runtime/docs/validation/jit-phase1-session-20261129.md).

The iPad default CPU normal dependency graph excludes `trames-jit`; its
AArch64 iOS check passes against this exact Runtime checkout. No JIT allocator
or native JIT implementation is added to the default iPad graph. Product UI,
CPU facade and guest artifacts are unchanged; no IPA/device installation occurs.

[Compressed check and dependency graph](jit-phase1-ipad-pin-20261129).
The Linux application comparison improves by about 60% to 5.414x/5.493x native;
the complete 1.30x performance budget remains open for Phases 2–4.

Follow-up: Runtime `75934d25` adopts the owner's in-place AND/ADD range guard
(code commit `42adfc8f`). Apple default JIT and the iOS CPU facade checks pass;
the dependency manifests and iPad product code are unchanged.
[Guard validation](../../runtime/docs/validation/jit-bias-mask-20261129.md).
