# Vulkan Phase 2: paired products — 2026-11-30

All four products pair Runtime `477d3a3d`. The [Runtime receipt](../../runtime/docs/validation/thunk-vulkan-phase2-20261130.md)
records generational object storage, independent interleaved recording indexes,
pool-local children/interests, compact dynamic layouts, paginated fixed resource
slots and one native driver call per normal descriptor update batch.

Four alternating microbenchmark cycles improve lookup 4.1–4.2x, interleaved
4096-resource retention 72–78x, bind 1.6–3.0x and batch32 2.7–3.3x. These are
isolated kernels, not application FPS. Object heads save 16 bytes; Backend adds
336 bytes plus retained scratch capacity. Page/index/stack costs and remaining
copy preparation work are explicit in the Runtime record.

Guest changes negotiate 128 records while keeping old hosts at 32, and pack
templates directly. Actual Alpine loader -> ICD -> current Runtime -> Apple GPU
compute/render output matches the previous ICD at both one and four CPUs (10
pairs); template worker calls fall 161 -> 159. Strict C/UBSan, packaging mismatch
rejection, original-musl ICD, Apple/Linux units/Clippy/native GPU and simultaneous
option rollback checks pass. Guest manifest includes the new negotiated limit.

Locked release iPad FFI, Mac, Linux and Android host-app checks and iOS device/
simulator checks pass. [Check receipts](thunk-vulkan-phase2-product-pins-20261130/checks.json)
retain logs and hashes. Mac uses archived current product sources with the
candidate Runtime and its unchanged CLI. Unchanged CPU/network acceptance is
reused. No app installation or public release is claimed. Unrelated CLI and
Finder metadata remain untouched. Continue ordered Phase 3.
