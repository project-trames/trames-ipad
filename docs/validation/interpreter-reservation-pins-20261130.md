# Interpreter reservation admission correction — 2026-11-30

All four product Runtime pins pair `201b9419`. The
[focused Runtime receipt](../../runtime/docs/validation/interpreter-reservation-loans-20261130.md)
retains the published-baseline failure and Apple/Linux passing oracle regressions.

The patch only changes cold write-page admission during an active local exclusive
reservation. Public CPU/configuration/platform interfaces and product wiring are
unchanged, so the [Phase 2 product checks](interpreter-phase2-product-pins-20261130.md)
are reused. No device install or public app release is claimed. In-progress
Phase 3 source/configuration changes are excluded from this correction; the
unrelated iPad CLI checkout remains untouched.
