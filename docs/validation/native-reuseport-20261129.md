# nc listener repair and local iPad update — 2026-11-29

`nc -l` failed because the native socket backend and original worker control
whitelist omitted Linux `SOL_SOCKET/SO_REUSEPORT` (1/15). Virtual TCP/UDP already
supported it. Runtime `e5ac8d2a` adds the native setter/getter and worker admission;
existing hybrid replay carries the option into a subsequently created guest
branch. It uses the retained host socket and socket2's platform constants, with
no new coordinator thread, synchronization object or mirrored option state.

[Runtime acceptance](../../runtime/docs/validation/socket-reuseport-20261129.md)
records Apple and Linux **240/240** related tests each, Clippy with warnings
denied on both, iOS compilation, native TCP/UDP port-sharing checks and guest
scalar/error/output-boundary tests. Twelve original Alpine netcat-openbsd
1.229.1-r0 cases passed bidirectional transfers: IPv4/IPv6, native/virtual,
1/4 interpreter CPUs, with native listeners restarted twice on the same port.
No new full gVisor, unrelated CPU or graphics sweep was run.

The paired Mac pin is committed in `7e6b26d` and its affected product dependencies
passed compilation. The iPad device Rust archive was rebuilt and source-checked;
the unchanged verified guest artifacts were reused. The dependency input digest
was refreshed for the already changed project spec so the normal Xcode resource
check passes; the reviewed dependency/notice inventory remains 139/117.

The connected iPad Air 11-inch (M3) received a **local 1.6.1 (53)** stable build,
with `CURRENT_PROJECT_VERSION=53 MARKETING_VERSION=1.6.1` supplied to Xcode.
The checked-in project and immutable public 1.6.1 release remain build 52.
The main app, File Provider and Share extension all report version 1.6.1/build
53 and passed deep signature verification. Installation was in place using
the same `org.trames.Trames` identity. Launch, independent device version query
and a later running-process check passed.

This is a local device update; GitHub Release assets and the submitted TestFlight
build were not replaced or resubmitted. Device acceptance covers install/startup;
the actual nc transfer matrix ran on the Apple-host interpreter. Raw bounded
receipts and device records remain under ignored
`target/validation-reuseport-20261129/`.
