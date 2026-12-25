# Guest video texture import and Firefox on Mac and Windows, 2026-12-25

## Pixel checks

* Apple M6, HVF ARM64 Guest, 2 vCPUs, 512 MiB. The paired glibc driver
  decoded four 320×240 IDRs. MoltenVK imported four R8 and four RG8 planes.
  Every Y byte matched 126 and both chroma channels matched 128. The monitor
  reported 16 submissions, zero losses and exit 0. The fixture reads back
  from Vulkan for comparison, without a VA download or CPU mapping of the
  decoder's planes. This covers the monitor path. The Mac Guest product
  launcher does not currently connect a desktop presenter to that path.
* Windows Dev, Debian amd64, RTX 4070 SUPER and UHD 770, Hosted and WHPX
  Guest. Each combination passed Vulkan and EGL/GLES, eight checks in total.
  A stock FFmpeg 7.1.1 build decoded a multislice 640×360 H.264 clip. The
  test exports before synchronizing and compares the first decoded picture
  including the coded 640×368 extent. It takes one VA download per test for
  its oracle. A child closes inherited FDs, receives the two planes through
  SCM_RIGHTS and compares every Y/UV byte. Both APIs matched the VA reference.
  See [separate software-decoder comparisons](guest-video-20261225.md) for
  motion coverage.

Build the [fixture](../../tests/fixtures/vaapi-native-import.c) on Linux.
For the fixed IDR test, include the paired Runtime checkout. Set the video
and Vulkan grants before boot and use the bundled ICD and VA driver.

```sh
src=tests/fixtures/vaapi-native-import.c
cc -O2 -DTEST_DIRECT "$src" -lvulkan -ldl -o direct
cc -O2 "$src" $(pkg-config --cflags --libs libavcodec libavformat libavutil libva libva-drm vulkan) -o import-vk
cc -O2 -DTEST_EGL -DEGL_NO_X11 -Wl,--export-dynamic "$src" \
   $(pkg-config --cflags --libs libavcodec libavformat libavutil libva libva-drm egl vulkan) -ldl -o import-egl
./direct
./import-vk sample.h264
./import-egl sample.h264
```

## Browser checks

Use an idle graphical session with its presenter connected. On the host
set `TRAMES_VIDEO_TRACE=1` before cold start. The RDD sandbox stays enabled.
Use a temporary profile and the stock Alpine Firefox 142 package. Generate
the clip outside the browser and run the test in the guest with Python 3.

```sh
ffmpeg -f lavfi -i testsrc2=size=640x360:rate=24 -frames:v 96 -c:v libx264 -pix_fmt yuv420p -movflags +faststart clip.mp4
python3 runtime/tests/perf/firefox-video.py clip.mp4
```

The browser must report successful VA initialization, video frame callbacks
and an ended event. Check the host log for R8/RG8 imports and absence of
`D3D11VA CPU readback`. Browser frame callbacks, plane imports, decoded
frames and physical display refreshes are different counters.

The initial NVIDIA test played to the end in software. With only
`LIBVA_DRIVERS_PATH` configured, the browser's sandbox broker denied opening
`/usr/local/lib/dri/trames_drv_video.so` with errno 13. Adding that directory
to the existing graphics library path gave 164 plane imports on Hosted and
188 on Guest. Removing it again on Hosted reproduced the denial and zero
imports. No sandbox preference was changed.

After updating both launchers, a fresh profile without test-side library
path overrides produced the following results on the RTX 4070 SUPER.

| Kernel | Firefox total | Dropped | Frame callbacks | Plane imports | Decoder CPU reads |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hosted | 96 | 11 | 87 | 172 | 0 |
| WHPX Guest | 96 | 1 | 95 | 192 | 0 |

Both environments stopped normally. The clip is silent and short. This
does not measure steady-state throughput, seeking, audio sync or long-run
resource use. The Windows codec profile remains progressive H.264 4:2:0.

The checked-in [regression test](../../runtime/tests/perf/firefox-video.py)
also passed after a second cold start in each kernel. Hosted reported 87
callbacks, 12 drops and 170 plane imports. Guest reported 94 callbacks,
one drop and 192 imports. Both reported 96 total, successful VA initialization,
no software shmem video frames and zero decoder CPU reads. A separate run of
`direct` passed four frames on each Windows kernel and adapter, with eight
plane imports and zero decoder readbacks per run.

## Mac HVF Guest Firefox

Apple M6, ARM64 Guest kernel, two vCPUs, 4096 MiB, Alpine 3.22, Firefox
142.0-r0, FFmpeg 6.1.2-r2 and libva 2.22.0-r1. The HVF test monitor's
offscreen Wayland presenter received the browser's composited GPU scenes.
The Mac desktop launcher and physical display were outside this test.

Boot an isolated Session image with the matching musl ICD, Trames VA driver
and paired Mesa 25.1.9 EGL/Gallium libraries. Enable `TRAMES_SESSION_GPU`,
`TRAMES_SESSION_DISPLAY`, `TRAMES_SESSION_VULKAN`, `TRAMES_SESSION_VIDEO` and
`TRAMES_VIDEO_TRACE` on the monitor with value 1. Use the browser check
above, with the following environment inside the Guest. The 1080p variant
uses `testsrc2=size=1920x1080:rate=24` and `-x264-params slices=4`.

```sh
export GALLIUM_DRIVER=zink MESA_LOADER_DRIVER_OVERRIDE=zink
export LIBGL_KOPPER_WAYLAND_NO_DRM=true
export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/trames.json
export LD_LIBRARY_PATH=/usr/local/lib/trames/graphics:/usr/local/lib/dri
export LIBVA_DRIVER_NAME=trames LIBVA_DRIVERS_PATH=/usr/local/lib/dri
```

Without the native Wayland switch, playback ended with 96 callbacks, but
Firefox reported software shmem frames and the monitor saw zero Vulkan
submissions. The hardware check correctly failed. With the switch, Firefox's
Wayland probe reported Zink on Apple M6 through MoltenVK, GLES 3.1 and
`/dev/dri/renderD128`. The stock monitor recorded 95 video callbacks, one
drop and 192 plane imports at 640×360. PCI detection and Zink capability
warnings remained in the log. No Firefox sandbox setting was changed.

For the following independent cold starts the test monitor logged the
VideoToolbox hardware property, successful output callbacks and calls to
`trames_video_frame_copy`. The runs used fresh profiles without a separate
graphics probe. Both reported hardware H.264, 96 Firefox VA-API frames,
zero software shmem video frames, an ended event, zero GPU losses and
clean exits.

| Clip | Hardware outputs | Video callbacks | Dropped | Y / UV imports | Decoder CPU reads |
| --- | ---: | ---: | ---: | ---: | ---: |
| 640×360 | 96 | 95 | 1 | 96 / 96 | 0 |
| 1920×1080 | 96 | 96 | 0 | 97 / 97 | 0 |

The import count measures calls and can exceed the number of decoded
frames. The separate [VA readback probe](../../runtime/tests/abi/guest/video_vaapi.c)
recorded four CPU reads for four frames with the same instrumentation.
Other graphics transfers still occur. These four-second silent clips do
not measure sustained frame rate, audio sync or pixel accuracy.

## Intel Firefox startup and shutdown remain open

The test machine reports Intel UHD Graphics 770 driver 30.0.101.1002.
When explicitly selecting Intel, Firefox reached Marionette but did not
finish creating a session on the blank page. The HTTP server received no
video request. Both Hosted and Guest reproduced the startup stall. This
occurs before invoking the video decoder. An earlier run without a connected
presenter was inconclusive and is excluded.

* Hosted Vulkan tracing showed command tapes followed by a two-batch
  `vkQueueSubmit` (operation 120) and repeated `vkWaitSemaphores` timeouts
  (119) in the same context. No presentation (91) followed for that context.
  The runtime calls the native semaphore wait with timeout zero.
* During shutdown a symbolized Hosted thread was in
  `Backend::clear_device` → `vkDeviceWaitIdle` → Intel's Vulkan driver →
  `NtGdiDdDDIWaitForSynchronizationObjectFromCpu`. This explains the delayed
  shutdown. Forcing the device to be destroyed while work may be outstanding
  would violate the lifetime of the retained resources.
* Disabling Zink command reordering did not fix the stall. That run logged
  `VK_ERROR_DEVICE_LOST` at queue submission. A separate native Windows
  experiment passed 64 iterations for each of one, two and four submit
  batches on each GPU, with a command buffer, timeline signal and fence.
  It did not reproduce the Firefox rendering workload. The first faulty
  command and the split of responsibility between the runtime, Mesa and the
  Intel driver are unknown. No driver update or global graphics workaround
  was applied.
* Two timed-out Dev tests required ending their own processes, once for
  WHPX and once for Hosted. The original environments reopened. Subsequent
  NVIDIA playback and direct Intel pixel checks completed and shut down
  normally. These checks are not an Intel Firefox acceptance.
