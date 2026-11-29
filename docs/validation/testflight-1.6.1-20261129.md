# iPad 1.6.1 (52) — TestFlight upload, 2026-11-29

Apple accepted the App Store Connect upload at **16:34:50 HKT** on
2026-11-29. Xcode reported `Upload succeeded`, `Uploaded Trames`, and
`EXPORT SUCCEEDED`; ContentDelivery reported `UPLOAD SUCCEEDED with no errors`.
Delivery UUID: `1576ec72-b69b-44b8-ba60-21f3f0fc8e35`.

The submitted app is `org.trames.Trames`, version **1.6.1**, build **52**.
Application source: `d6765c97d8579fa63ac1fac332ef76ab55828cb3`; Runtime pin:
`696a454fa3f016d44ac57d3c13edadb670006e2c`; CLI pin:
`978a7151472299ca9793ba27954df1b3d18d1a1f`.

## Upload correction

The first upload failed Apple's required-icon validation because XcodeGen's
default target settings overrode the project-wide `TARGETED_DEVICE_FAMILY: 2`
with `1,2`. The resulting archive advertised iPhone support despite its
iPad-only icon catalog. The app, File Provider, and Share extension now each
explicitly set their target device family to `2`. Regenerating the project
and archiving again produced `UIDeviceFamily = [2]` in all three shipping
bundles. No iPhone icon or iPhone support was added.

## Validation and scope

- Xcode 27.2 Release archive succeeded after the target-setting correction.
- All three shipping bundles have matching 1.6.1 (52) metadata and the expected
  App Group, bundled project privacy manifests, and valid deep signatures.
- Existing source-checked Rust and guest payloads were reused; the archive's
  existing resource validation phase passed.
- The corrected upload passed Apple server analysis and completed delivery.
- Upload configuration permits external testing and preserves build number 52.
- No Runtime, guest execution, or Swift implementation changed. The existing
  [1.6.1 acceptance](release-1.6.1.md) applies; no broad CPU, Linux, network,
  or graphical acceptance was repeated for this Apple metadata correction.

Apple's upload receipt states that the uploaded package is processing. Upload
acceptance does not mean TestFlight App Review approval or tester distribution.
No tester invitations, TestFlight review submission, or App Store release were
performed as part of this upload.

The local archive, checks, exporter options, and upload receipt are under
ignored `target/testflight-1.6.1-20261129/`. The final archive is
`Trames-ipad.xcarchive`. Xcode distribution logs are local only because they
may include authentication material. See the
[machine-readable delivery summary](testflight-1.6.1-20261129.json).

## Beta review submission — 2026-11-29

After Apple finished processing, build 1.6.1 (52) appeared in Firefox's
TestFlight page. The owner chose to exclude France for this distribution.
The encryption questionnaire was completed with standard encryption outside
or alongside Apple OS encryption, based on the archived app's vendored
OpenSSL AES acceleration; France distribution was answered No. The build
then changed from missing export compliance to Ready to Submit.

An empty `Internal Testing` group was created with automatic distribution
disabled, followed by the `External Beta` group. Build 1.6.1 (52) was added
to the external group and submitted to TestFlight App Review. Firefox visibly
confirmed **Waiting for Review / 正在等待审核**. Automatic tester notifications
were disabled; there were no testers and no public invitation link was created.

The owner specified that this initial TestFlight should test Trames's general
product functions. The submitted What to Test text therefore covers Linux
environments and package workflows, terminals and floating windows, the built-in
browser, Files/mounts/Share Sheet, Wayland/Xwayland/Vulkan, settings/language/theme,
and lifecycle/persistence. It contains no IP_TOS-specific regression request.
The saved build text was reopened and verified after submission. The existing
Beta App Description already described the general product and was left intact.

The exact submitted test text is included in the machine-readable summary;
a local plain-text copy is at
`target/testflight-1.6.1-20261129/what-to-test-general.txt`. Contact details and
authentication data are omitted from this record. This submission is awaiting
Apple's review and is not an approval or a public tester launch.
