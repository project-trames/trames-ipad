# Submission Phase 4: paired products — 2026-11-30

All four products pair Runtime `2b952132`. The [Runtime receipt](../../runtime/docs/validation/thunk-vulkan-phase4-20261130.md)
records physical-completion-only private queue-fence reuse, frozen static roots,
weak descriptor-snapshot memo keys and shared coherent interval maps. WSI acquire
backing is excluded from recycling to preserve per-use signal isolation.

Thirty-two sequential no-fence submissions use one create / 31 resets. Four-cycle
1024-root metadata kernels improve submit time 14.1x Linux / 79.5x Apple; recording
admission grows 36% / 62%. Pool-only CPU benefits are variable and one Apple arm
regresses; full raw ablations and retained-memory costs are explicit. These are
metadata kernels rather than application FPS.

Apple/Linux units, strict Clippy, 25/11 native GPU cases, lifetime/snapshot tests
and simultaneous option rollback pass. The original Alpine loader and unchanged
Phase 3 ICD produce byte-equal compute/render output with old/new Runtime at
one/four CPUs (10 pairs). A four-CPU rollback pair also passes. Guest call counts
are unchanged. Unchanged CPU/network and Guest artifact checks are reused.

Locked release FFI/Mac/Linux/Android host-app and iOS device/simulator checks pass;
[check receipts](thunk-vulkan-phase4-product-pins-20261130/checks.json) retain logs
and hashes. Existing unrelated CLI/Finder metadata is preserved. No app
installation or public release is claimed. Continue ordered Phase 5.
