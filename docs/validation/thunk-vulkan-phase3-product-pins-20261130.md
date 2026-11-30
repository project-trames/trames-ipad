# Command tape Phase 3: paired products — 2026-11-30

All four products pair Runtime `931ab973`. The [Runtime receipt](../../runtime/docs/validation/thunk-vulkan-phase3-20261130.md)
records negotiated compact arguments, reusable 64KiB tapes, merged End,
whole-snapshot header preflight, reused Device references, indexed vertex
tracking and stack/borrowed common recording payloads. Legacy hosts and guest
options retain the original wire path.

Four alternating cycles improve actual native viewport recording 1.97x Apple /
1.70x Linux over the preceding Runtime. Old fixed/new fixed/tape Rust allocations
are 131/3/0 per publication, with 64/64/1024 commands. These are host kernels;
driver C allocations, first-growth costs and complex graphics/sync/query
allocations are outside that zero-allocation result. Cache/stack costs and
retained-capacity overhead are explicit. The all-command goal remains partial.

Actual Alpine loader -> ICD -> final Runtime -> Apple GPU compute/render output
matches the Phase 2 ICD at one and four CPUs (10 pairs). Small compute scenes
save six NativeCalls; tested render scenes save three. Disabling both new guest
options restores old output and call counts. A final single-descriptor compact
prefix has sanitizer and actual four-CPU template-compute follow-up coverage.

Apple/Linux units, strict Clippy, native GPU, C sanitizer/compatibility tests,
original-musl ICD and artifact checks pass. Locked release FFI/Mac/Linux/Android
host-app checks and iOS device/simulator checks pass; [check receipts](thunk-vulkan-phase3-product-pins-20261130/checks.json)
retain logs/hashes. The existing CLI checkout is preserved and identified in
the Runtime record. Unchanged CPU/network acceptance is reused. No app
installation or public release is claimed. Continue ordered Phase 4.
