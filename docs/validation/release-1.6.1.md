# iPad 1.6.1, build 52 — 2026-11-29

[Release](https://github.com/project-trames/trames-ipad/releases/tag/v1.6.1) ·
[Machine-readable acceptance](release-1.6.1.json) ·
[Shared socket-QoS acceptance](../../runtime/docs/validation/socket-qos-20261129.md)

This release fixes OpenSSH's `IP_TOS 184: Protocol not available` warning.
The shared Runtime implements TCP IPv4 TOS and IPv6 traffic class on the retained
native socket and virtual TCP, including accepted connections, packet headers,
worker controls, hybrid replay and trusted-gateway forwarding. No coordinator
thread is added. Runtime pin: `696a454fa3f016d44ac57d3c13edadb670006e2c`;
the paired Mac pin is delivered in `fc90d71`.

Apple and Linux each passed 238 related network/syscall tests and Clippy.
Eight original OpenSSH sessions passed login, remote command execution and clean
exit: native/virtual networking, IPv4/IPv6 and 1/4 interpreter CPUs. Both iOS Rust
targets built from current sources; the signed iPad Release build succeeded.
Unchanged verified guest graphics/video/native-compute payloads and upstream CPU
acceptance are reused.

Simulator acceptance covers two localization tests, the real Alpine DNS/HTTPS
probe and English/Chinese launch/settings flows, five distinct passing tests.
The old UI test still expected “New Terminal”; its assertions were updated to
the existing “New / 新建” menu, with no product UI change. Only the affected
language cases were rerun. The packager also needed a delivery fix: Share
extensions now receive their own metadata validation rather than being treated
as File Providers. Actual-bundle packaging and three invalid-metadata cases pass.

The connected iPad Air 11-inch (M3) was updated in place to stable
`org.trames.Trames` **1.6.1 (52)**. Installation, launch and a later process check
succeeded. Both File Provider and Share extensions are version 1.6.1 (52), use
the same group and passed deep signature verification. The existing application
identity and data container were retained.

The public artifact is `Trames-1.6.1-build52-unsigned.ipa`, 36,414,810 bytes,
SHA-256 `5d5721bde39c69f2c3cdd36f6397bc8fcd1dc3673d4700c641d69825699c6d1e`.
It includes all three bundles, removes device-specific profiles/signatures and
excludes DEBUG-only offline graphics fixtures. Its executable code sections
match the signed build installed on the iPad. The corresponding-source archive
contains exact application/Runtime/Mac exports and pinned original native guest
and MoltenVK sources, patches, recipes and licenses.

This acceptance does not claim a new full gVisor sweep or physical-device SSH
workload test. The eight SSH sessions ran on the Apple-host interpreter; physical
acceptance covers the actual release installation and startup. Raw receipts are
under ignored `target/validation-socket-qos-20261129/`.
