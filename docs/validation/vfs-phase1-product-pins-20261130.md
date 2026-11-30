# VFS Phase 1 paired products — 2026-12-01

Runtime: `3fd7455979602d916988fefbd10d54ddc36a9e79`.
Series filenames retain the 2026-11-30 plan date. Pair iPad/FFI, Mac, Linux and
Android with that Runtime and the direct SHA-256 dependency in their lockfiles.
iPad also includes the independent v3/v4/v5 + WAL01/WAL02 File Provider reader.

[Build/type evidence and checksums](vfs-phase1-product-pins-20261130/checks.json)
includes FFI, Mac, Linux product, Android host-cost-app, iOS device/simulator VFS,
and independent File Provider checks. Product snapshots consumed the exact
frozen candidate source recorded by the Runtime receipt; no P2 code was compiled
into those checks. Final Swift reader: 402 cases and real extension-source
Swift type check. Device/simulator extension builds returned zero with an
Xcode diagnostic and existing deprecations; those original logs are retained.
These are compilation/reader checks, not installs or end-to-end device acceptance.

SHA-256 0.10.9 already existed in the reviewed locked closure. Generated notice
input hashes were refreshed and checked; no package coordinates or original
notice text changed. All four product pin/lock preflights passed before these
commits. The unrelated CLI gitlink and external Mac untracked files are preserved.

[Implementation, four alternating cohorts, costs, failures and rollback limits](../../runtime/docs/validation/vfs-phase1-20261130.md).
M1: 39,161 / 115,184 ops/s Apple / Linux (661x / 1615x). Apple private stat remains
9.0% slower by the formal median and is carried forward with optimization enabled;
its cause is unproven after an additional unchanged-candidate control. Apple M1
peak process RSS rises 7.66MiB; Linux falls 2.59MiB. Full sync after the separate
8MiB write fixture costs 293 / 1397ms; no zero-cost durability claim.

Production rollback must keep deferred disk policy and compatible format readers.
Old Runtime cannot read v5/WAL02/bound grants; reverting code alone is not a data
downgrade. Use a forward fix or validated selective reversion. Do not re-enable
per-operation fsync, truncate journals, or reset existing stores as a workaround.
