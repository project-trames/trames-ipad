# Desktop Guest PCM acceptance, 2026-12-26

Runtime `3bbdcc51`, Mac `b0fc453`, Windows `3069b02`. Both desktop channels used
the same Runtime revision. Desktop Linux defaults to playback with capture
disabled. Explicit settings survive upgrades. Existing desktop environments on
the two test machines were deliberately configured for output only.

## Checks

- The direct ABI probe in `runtime/tests/abi/guest/session_audio.c` ran on
  AArch64 HVF and amd64 WHPX in Guest and Hosted modes. It checks output-only
  capabilities, denied capture, 4,096 silent frames, eventfd notification,
  progress, reset, close and invalidated handles.
- Mac Stable ran `aplay -D default -t raw -f S16_LE -c2 -r48000` with 49,152
  zero bytes on Alpine under each kernel. Installed Debian environments on
  Stable (Hosted) and Dev (Guest) also opened ALSA locally via Python ctypes,
  wrote 12 blocks of 1,024 frames, drained and closed.
- Windows Alpine ran the same ctypes sequence on Dev and the staged Stable
  package under both kernels in the interactive desktop session. Link the
  plugin to libasound.so.2 even on musl. A locally loaded ALSA library otherwise
  leaves ioplug symbols unresolved. Writes smaller than one period previously
  exhausted WinMM headers before ALSA's reported capacity. The repeated writes
  test exercises this case and a partial tail.
- Linux passed the three distro audio tests, two trames-audio library tests
  and the trames-session session_devices example build check.

The playback probes used silence. They establish stream progress and drain.
They do not measure audible quality, latency, long playback or A/V sync.
No microphone samples were collected.

## Installed systems

Mac retained the prior kernel and network selections, and comparing environment
configuration before and after found no changes outside the two audio fields.
The existing application container returned to healthy.

Windows Stable retained the prior Guest deployment. The main service image
lacks the usual system libasound and aplay. The plugin and ALSA default
configuration were present. The direct ABI probe passed inside that running
Guest, then its temporary executable was removed. No packages were installed
into that image. Application-level Windows ALSA evidence above is from Alpine.

All 11 Windows containers were running on two consecutive checks with
unchanged start times and zero restart counts. Both health-checked services
were healthy. The 18 published routes accepted connections, HTTP responses
matched the previous IPv4 and IPv6 baseline, PostgreSQL passed pg_isready,
Redis finished loading and answered PONG, and the tray and presenter were
running in the original desktop session.
