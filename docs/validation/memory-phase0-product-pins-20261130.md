# Memory Phase 0 product pins — 2026-11-30

All four products advance to Runtime `4a2e572db896c564047356f7b6c449b4c8d6b661` for the shared baseline/diagnostics.
The optional bench-internals feature is excluded from production defaults; no
product configuration or public production CPU/memory API changes. Identical
inline fault-window membership logic is shared with its manual measurement.
Apple/Linux memory suites, manual diagnostic cases, strict Clippy and default
memory builds pass. Phase-5 product/iOS checks of the unchanged caller/platform
interfaces are reused.

See [the baseline and evidence](../../runtime/docs/validation/memory-phase0-20261130.md).
Unrelated CLI work and Finder files remain outside this delivery.
