# Coherent memory Phase 1: paired products — 2026-11-30

All four products pair Runtime `676498e8`. The [Runtime receipt](../../runtime/docs/validation/thunk-vulkan-phase1-20261130.md)
records dedicated small-buffer imports, corrected native host-pointer import
chains, aligned word merges, failure-safe baseline commits and qualified serial
observations. Dedicated memory retains the original guest logical bounds.

Four alternating merge-kernel cycles improve unchanged upload 12–15x,
unchanged download 10.5–13.3x and dense download 4.5–4.9x. These are merge
kernels, not complete graphics synchronization or FPS results; the plan's
20–40x estimate remains unmet. Cache/padding overhead, global serial-write
false misses and the shared/hardware provider limitation are explicit.

Locked release iPad FFI, Mac, Linux and Android host-app checks pass;
[check receipts](thunk-vulkan-phase1-product-pins-20261130/checks.json) retain
logs and hashes. Apple/Linux native-code observation cases, word/original-byte
oracles, actual driver regressions, rollback options and metadata budgets pass.
Nineteen original patched Apple GPU cases pass serially. iOS device and simulator
checks pass. Unchanged CPU, network and guest ICD acceptance is reused.

No app installation or public release is claimed. The unrelated CLI checkout
and external Finder metadata remain untouched. Continue ordered Phase 2 object,
interleaved recording and descriptor optimization.
