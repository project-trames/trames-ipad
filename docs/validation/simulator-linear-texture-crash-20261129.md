# Simulator linear texture crash, 2026-11-29

## Evidence

The two macOS crash reports `Trames-2026-11-29-140318.ips` and
`Trames-2026-11-29-144303.ips` record SIGABRT at 14:02:48 and 14:42:38 +0800.
Both executables are iOS Simulator apps on device
`23787BAD-1A47-4991-A225-439771720ED4`, not the native macOS product.
They are builds 50 (1.5.4) and 51 (1.6.0), respectively.
Both fault stacks follow `Backend::write_descriptors` → `vkUpdateDescriptorSets`
→ `MVKImagePlane::getMTLTexture` →
`-[MTLSimBuffer newTextureWithDescriptor:offset:bytesPerRow:]` → Metal assertion.

The second run's exported XCTest standard output contains:

```text
Linear texture can only be created on buffers with MTLStorageModePrivate in the simulator
```

It failed in
`LocalWaylandTests/testOriginalGuestClientsNativeIMEAndVkcubeReachMetalDrawables`
after the info, windows, SHM and editor stages passed, when starting the original
`vkcube` client. The first report has the same native failure stack; its exact
guest invocation is not separately established.

## Correction

Patch 0012 prevents ordinary host-visible linear images from taking MoltenVK's
buffer-backed texture path on `MVK_OS_SIMULATOR`. These images use its existing
standalone texture and host flush/pull implementation. Simulator shared memory
cannot supply the linear buffer view that the original branch attempted.
Private buffer-backed images retain their existing path. The patch does not
change atomic-image emulation or promise to cover other simulator limitations.
The new branch is compiled out for macOS and physical iOS targets.

The build recipe applies the patch to a separate copy of the verified upstream
source, records its SHA-256, and includes it in cache/artifact validation.
The artifact regression checks reject a native build missing this patch. Its
old guest fixture wire revision was also updated from 21 to the existing
production revision 22 so that the native checks actually execute.

## Validation

- Pinned upstream source verification with all MoltenVK patches: passed.
- `python3 tests/integration/ios-guest-artifact.py`: passed, including rejecting
  a missing simulator image patch.
- Existing guest Vulkan, glibc and VA-API/FFmpeg resource checks: passed; these
  guest binaries and Runtime sources are unchanged.
- Third-party notice consistency: passed.

- Patched MoltenVK native builds: macOS arm64, iOS arm64, iOS Simulator arm64
  all passed, with the patch hash recorded in each `build.json`.
- Release `trames-ffi` rebuilt/staged for `aarch64-apple-ios-sim`; the iOS app
  linked successfully with source-checked native and unchanged guest resources.
- Same simulator, `LocalWaylandTests` and `LocalVulkanTests`: **9 passed,
  0 failed, 0 skipped**. The original Wayland/vkcube/vkmark client regression,
  sampled textures, coherent CPU/GPU memory, compute, rendering, and swapchain
  tests all passed. Result: `graphics-regression.xcresult`, summary
  `graphics-summary.json` under the local artifact directory below.
- No new `Trames-*.ips` crash report appeared during this regression.
- Nonblocking XCTest diagnostics collection warned that its `xcrun simctl`
  lookup used the system CommandLineTools path; the actual test command exited
  zero and the xcresult summary reports all nine test cases passed. An existing
  QoS inversion warning was also recorded. Neither is the Metal assertion.

This changes the installed simulator test app. The native Mac app and physical
iPad installation were not replaced. Linux's Vulkan implementation and the
shared Runtime are unchanged; their existing validation is reused.

Local diagnostic exports, build logs, and regression results are retained under
`target/crash-triage-20261129/`. No full CPU/Linux/network suite was rerun for
this simulator-only native-driver correction.
