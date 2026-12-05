# App Store Connect 1.7.0 (63), 2026-12-05

Prepared the current iPad product main with Runtime `75dade55a17c9a5c811216f036f7e0a1789d098a` and CLI `978a7151472299ca9793ba27954df1b3d18d1a1f` for App Store Connect. This includes the shared zero-page atomic repair, merged Runtime work and the previously validated Firefox dynamic-code cache repair. iOS execution stays AArch64 on AArch64.

## Preparation and validation

- Bumped only the shipping build number from 62 to 63; the marketing version remains 1.7.0. Regenerated the dependency input receipt for this metadata change.
- The current source already targets both iPhone and iPad. Its previous icon catalog contained only iPad variants; switched the existing 1024px artwork to [Xcode's single-size iOS catalog format](https://developer.apple.com/documentation/xcode/configuring-your-app-icon). Apple asset compilation produced the required iPhone 120px icon as well as iPad assets. No icon artwork changed. Old unused size images are retained in source; actool reports unassigned-child warnings for those files.
- Rebuilt and source-checked the device Rust static archive against the pinned Runtime, reusing the validated native MoltenVK library.
- The old staged video driver did not match the current multi-architecture recipe/source inventory. Reused the previously built and verified current-source **AArch64 musl** driver (`02bad185d76f2f26884b32748d1503bb99135050279d24e5f9592e69c905a828`). Paired FFmpeg and all remaining guest/native payload hash checks passed; no AMD64 guest payload is staged for iOS.
- Xcode 27.2 Release archive passed. The existing generated project was used with explicit `CURRENT_PROJECT_VERSION=63 MARKETING_VERSION=1.7.0` overrides, matching project.yml; XcodeGen is unavailable in this host's current tooling.
- The app, File Provider and Share extension all have matching 1.7.0 (63), device ARM64 Mach-O executables, iOS device platform, device families `[1,2]`, the original App Group and project privacy manifests. Deep/strict signatures passed on all three.
- Debug graphics acceptance resources are stripped from Release. The app links the static Rust archive without an external `libtrames_ffi.dylib` dependency.
- Notices validation passed for 139 reviewed dependencies. Existing Runtime Apple/Linux tests and interpreter Session conformance are reused because this release adds only shipping metadata/icon configuration. This is not a new physical-device acceptance run of build 63.

See [the machine-readable validation receipt](app-store-1.7.0-build63-20261205.json). Raw archive/export logs remain local under `target/app-store-1.7.0-build63/`; distribution logs can contain account/authentication data and are not published.

## Delivery

Apple accepted the upload at **2026-12-05 15:50:32 HKT**. Xcode returned exit 0 after 100.37 seconds and reported `Upload succeeded`, `Uploaded Trames` and `EXPORT SUCCEEDED`. Uploaded application source is `54bfdaaca13f37e440838d13190bae289aa43243`.

The App Store Connect TestFlight upload table visibly lists **version 1.7.0, build 63**, status **Processing / 正在处理**, created Dec 5 at 3:50 PM. The export permits external testing and preserves the exact build number. The currently waiting **1.6.1 App Store review** was retained. Once Apple finishes processing, the owner can select the new 1.7.0 build while updating the store version. Upload/processing is not App Review approval or a public release; no old review was canceled and no tester notification was sent.
