# Shared Runtime Phase 2 pin — 2026-11-29

Runtime `0aa4fc9e1b72273b4d10e17fd5e16fb7169935cd` adds the optional Linux/Android
resident-register JIT ABI. The iPad CPU dependency graph still excludes JIT and
executable-code allocation. Default Apple differential tests pass 153/153,
strict all-target JIT Clippy and the AArch64 iOS CPU facade check pass. The new
ABI source is compiled out on Apple; unchanged shared Memory checks are reused.
No product UI, guest artifact or IPA installation changes in this batch.

The live `runtime-version.json` revision is synchronized with the submodule;
its original extraction-provenance SHA-256 is retained. This also corrects the
stale live revision that the execution-boundary script detected while pairing.
The boundary/dependency check passes against the clean pinned Runtime.

[Runtime implementation and acceptance](../../runtime/docs/validation/jit-phase2-pinned-20261129.md)
records 97 Linux unit passes (4 existing explicit audits ignored), 158 native
differential passes, Android cross-check and Core CPU probe. Matched gzip shows
no clear gain (5.362x/5.634x native), and shared writable helper modes regress
15–38%; the 1.30x gate remains unaccepted. Phases 3–4 remain open.
