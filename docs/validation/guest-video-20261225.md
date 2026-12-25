# Guest and Windows VA-API validation, 2026-12-25

## Coverage

The Apple test runs an ARM64 Session under HVF with two vCPUs and 512 MiB.
The monitor receives `TRAMES_SESSION_GPU=1`, `TRAMES_SESSION_VIDEO=1` and
`TRAMES_SESSION_VULKAN=0`. The freestanding
[probe](../../runtime/tests/abi/guest/session_video.c) reuses a surface for four
320×240 IDRs. Each completion consumes one eventfd notification. It checks
all 115,200 bytes of each NV12 frame (Y 126 and UV 128), obtains two different
plane descriptors and closes them. The run returned zero with 15 GPU device
exits and zero Vulkan submissions. A preliminary 32×32 fixture failed to
produce a valid frame on this Mac. Small-frame compatibility is open.

The Windows checks use the installed Dev release, a Debian amd64 environment,
Hosted and a four-vCPU 4096 MiB WHPX Guest. The compiled
[driver probe](../../runtime/tests/abi/guest/video_vaapi.c) loads the paired
glibc VA driver, exercises its VLD entry points and checks both the NV12 image
and separate plane mappings after fd close. The musl driver was built separately.
No Stable installation was changed.

## Motion test

The synthetic 24-frame High Profile clip has two IDRs, reference pictures,
B frames and a 640×360 visible region inside a 640×368 coded picture. Generate
and compare one NV12 digest per output frame in presentation order.

```sh
ffmpeg -f lavfi -i testsrc2=size=640x360:rate=24 -frames:v 24 -c:v libx264 \
    -profile:v high -g 12 -bf 2 -refs 3 va24.h264
ffmpeg -i va24.h264 -pix_fmt nv12 -f framemd5 reference.txt
ffmpeg -xerror -threads 1 -hwaccel vaapi -hwaccel_device /dev/dri/renderD128 \
    -hwaccel_output_format vaapi -i va24.h264 -vf hwdownload,format=nv12 \
    -c:v rawvideo -threads 1 -f framemd5 -
```

Windows FFmpeg 6.1 generated the reference. The Linux FFmpeg 7.1.1 client
was built from the upstream sources with libva and libdrm, without the
Trames HEVC/AV1 patch. Software decoding inside Hosted matched 24/24 frames.
Use `TRAMES_VIDEO_TRACE=1` on the host to record D3D11 adapter selection.

Repeat at 1920×1080 with `-x264-params slices=4` before the output filename.
Both tests require VA surfaces as input to the download filter. The logs identify
the Trames driver, the D3D11 adapter and zero decoder errors.

| Windows Dev deployment | Adapter | Driver probe | 640×360 matched | 1920×1080 matched |
| --- | --- | ---: | ---: | ---: |
| Hosted | RTX 4070 SUPER (10de:2783) | 4/4 | 24/24 | 24/24 |
| Guest | RTX 4070 SUPER (10de:2783) | 4/4 | 24/24 | 24/24 |
| Hosted | UHD 770 (8086:4680) | 4/4 | 24/24 | 24/24 |
| Guest | UHD 770 (8086:4680) | 4/4 | 24/24 | 24/24 |

The WHPX monitor reported 75 GPU exits per motion run, zero Vulkan submissions
and zero lost events. The NVIDIA driver probe also passed on Alpine musl in
both deployments. Early Debian probes rejected driver initialization on both
kernels. Adding the missing video auxiliary-vector entry to the common amd64
initial stack fixed both.

## Additional checks and limits

* The same dynamic probe passed with separate ARM64 glibc and musl builds
  inside the Mac HVF Guest. The existing musl driver used by the default Mac
  packaging path also passed. Verified resource selection and copying separately
  from app signing. No full Mac desktop bundle acceptance was performed.
* Three authorized native VideoToolbox callback, teardown and invalid-packet
  tests passed. The shared transport (40), resident session (7) and bridge (1)
  tests passed. A Linux ARM64 cargo check covered Session, distro, video and
  Vulkan. Linux has no native decode backend in this change.
* These checks cover decoded pixels, descriptor lifetime and completion.
  They do not measure sustained performance, audio sync, browser playback or
  direct GPU presentation. Other codecs were not exercised through Guest or
  Windows. The Windows adapter accepts progressive H.264 POC types 0 and 2.
