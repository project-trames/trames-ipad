/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef TRAMES_H
#define TRAMES_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
/* ABI v3 (single production interpreter): caller-owned byte buffers, max 65536 bytes, no retained byte pointers.
 * Null allowed only with length/capacity 0. UTF-8 JSON and errors have no NUL.
 * Session handles are process-wide, thread-safe, monotonic and never reused.
 * All fallible int32 calls return -1 on failure; read trames_last_error on the
 * same calling thread. Open returns 0 on failure. Close cancels asynchronously.
 * At most 8 workers (including workers finishing cancellation), 64 KiB queues.
 * Input/output return bytes accepted/drained, including 0 for backpressure.
 * Transfer and timezone synchronization block; run them on a background queue.
 * Session operations do not call Swift. The opt-in cold installer below has a
 * synchronous caller-thread progress callback, never a runtime service thread.
 */
uint32_t trames_abi_version(void);
int32_t trames_environment_config(const uint8_t *json,uint32_t length,uint8_t *output,uint32_t capacity);
/* Native-only Metal target, retained until all native surface/swapchain leases
 * end. Configure fixed layer bounds/drawableSize on main before attaching.
 * Window movement/scale uses its parent transform. Pointer is never guest data.
 * detach invalidates old surfaces; status is {width,height,presented} JSON. */
int32_t trames_session_display_attach(uint64_t handle, void *metal_layer, uint32_t width, uint32_t height);
int32_t trames_session_display_detach(uint64_t handle);
int32_t trames_session_display_status(uint64_t handle, uint8_t *json, uint32_t capacity);
int32_t trames_environment_install(const uint8_t *json, uint32_t length);
/* Progress JSON is borrowed only during callback; callback/context are valid
 * through this blocking call and never retained. Return 0 to cancel, 1 to
 * continue. Do not unwind/reenter installation from the callback. */
typedef int32_t (*TramesInstallProgressCallback)(const uint8_t *json, uint32_t length, void *context);
int32_t trames_environment_install_progress(const uint8_t *json, uint32_t length, TramesInstallProgressCallback callback, void *context);
#ifdef TRAMES_ENABLE_ANDROID
int32_t trames_android_package_plan(const uint8_t *path, uint32_t length, uint8_t *output, uint32_t capacity);
#endif
/* Destructive native-only store reset, {"store":"/authorized/private/store"}.
 * Serialize against new opens; returns 1 while a worker owns the lock, 0 after
 * deletion, -1 on error. Call on a background queue after closing sessions. */
int32_t trames_environment_reset(const uint8_t *json, uint32_t length);
uint64_t trames_session_open(const uint8_t *json, uint32_t length);
int32_t trames_session_input(uint64_t handle, const uint8_t *bytes, uint32_t length);
int32_t trames_session_output(uint64_t handle, uint8_t *bytes, uint32_t capacity);
int32_t trames_session_status(uint64_t handle, uint8_t *json, uint32_t capacity);
/* Explicit caller-thread process accounting, including before open/after close.
 * JSON: pid, resident_bytes, physical_footprint_bytes (null off Apple), and
 * runtime_workers (includes asynchronous close still finishing). Embedded
 * manager/runtime/guest share this process; this is not guest-only RSS. No
 * polling thread, guest wake, or session handle is required. */
int32_t trames_process_memory(uint8_t *json, uint32_t capacity);
int32_t trames_session_resize(uint64_t handle, uint16_t rows, uint16_t columns);
int32_t trames_session_gpu_suspended(uint64_t handle, uint32_t suspended);
int32_t trames_session_pause(uint64_t handle, uint32_t paused);
#ifdef TRAMES_ENABLE_ANDROID
/* Explicit Android-only diagnostic: original property/input/display queries
 * and one-shot warning/crash logcat (no interpolated command or guest input),
 * saved to /data/local/tmp/trames-logcat.txt. Blocks up to 45 seconds; call on
 * a background queue. One capture/session; no persistent process or polling. */
int32_t trames_session_android_logcat(uint64_t handle);
#endif
/* Opt-in {"multiple_terminals":true}: one Linux/init/VFS/network, independent
 * guest PTYs/shells. Legacy input/output/resize address terminal 1. Closing a
 * terminal sends its PTY hangup, never cancels the environment. At most 32 live
 * terminals, 64 KiB input/output per terminal. Open is asynchronous, IDs never
 * reused; status JSON has phase/error/exit_code (PTY exit code can be null).
 * Closing before startup is allowed. Close session to stop the entire guest. */
uint64_t trames_session_terminal_open(uint64_t session);
int32_t trames_session_terminal_input(uint64_t session, uint64_t terminal, const uint8_t *bytes, uint32_t length);
int32_t trames_session_terminal_output(uint64_t session, uint64_t terminal, uint8_t *bytes, uint32_t capacity);
int32_t trames_session_terminal_resize(uint64_t session, uint64_t terminal, uint16_t rows, uint16_t columns);
int32_t trames_session_terminal_status(uint64_t session, uint64_t terminal, uint8_t *json, uint32_t capacity);
int32_t trames_session_terminal_close(uint64_t session, uint64_t terminal);
/* Live host directory mount/unmount on a running session. Call on a background queue.
 * Mount JSON: {"target":"/mnt/iPad/Name","host":"/host/dir","readonly":false}.
 * Unmount JSON: {"target":"/mnt/iPad/Name"}. */
int32_t trames_session_mount_host(uint64_t handle, const uint8_t *json, uint32_t length);
int32_t trames_session_unmount_host(uint64_t handle, const uint8_t *json, uint32_t length);
/* Host-supplied original timezone rules: {"identifier":"Area/City","data":[TZif bytes]}.
 * Updates /etc/localtime, /etc/timezone and the named zoneinfo file. Does not
 * override guest TZ. Call after resuming; existing libc caches follow normal
 * musl semantics, so new processes observe updated default rules. */
int32_t trames_session_timezone(uint64_t handle, const uint8_t *json, uint32_t length);
/* Reserve a single-use transfer token before dispatching/cancelling a copy.
 * Cancel affects only that copy, including one not yet enqueued. Token 0 in a
 * transfer request preserves the synchronous ABI. At most 8 reserved tickets.
 * A request consumes its ticket even on path/cancellation errors. */
uint64_t trames_session_transfer_begin(uint64_t handle);
int32_t trames_session_transfer_cancel(uint64_t handle, uint64_t token);
int32_t trames_session_transfer(uint64_t handle, const uint8_t *json, uint32_t length);
/* Conditional editor replacement, including expected inode/base and replacement
 * SHA-256. Returns committed inode (also on an idempotent retry), or 0 on error.
 * Can commit while initially_paused/paused, before guest execution resumes. */
uint64_t trames_session_commit_edit(uint64_t handle, const uint8_t *json, uint32_t length);
/* Native iOS embedding may pass store_owner_lock in open/install/reset JSON.
 * Every operation on that store must use the same app-private absolute lock
 * path. Shared-container file locks cannot survive iOS app suspension. */
/* Bridge v1 NDJSON, max 32768 bytes/frame, 16 connections, 32 native requests
 * per session (8 per connection), 120 second consent deadline. Poll returns
 * 0 for no request; capacity errors do not claim it. Native effects require
 * explicit frontend consent. Replies reject expired/cancelled/closed tickets.
 * active returns 1/0, or -1 for an invalid handle. No callbacks into Swift. */
int32_t trames_session_bridge_poll(uint64_t handle, uint8_t *json, uint32_t capacity);
int32_t trames_session_bridge_reply(uint64_t handle, const uint8_t *json, uint32_t length);
int32_t trames_session_bridge_active(uint64_t handle, uint64_t ticket);
int32_t trames_session_close(uint64_t handle);
/* Loopback-only SOCKS5 proxy dialing through this session's guest root network
 * (including virtual Docker bridge subnets without port mapping). Returns the
 * bound 127.0.0.1 port (>0), or -1 on error. */
int32_t trames_session_web_proxy_port(uint64_t handle);
/* Snapshot currently listening TCP ports in the guest root network as JSON. */
int32_t trames_session_listening_ports(uint64_t handle, uint8_t *json, uint32_t capacity);
int32_t trames_last_error(uint8_t *bytes, uint32_t capacity);
/* Native Wayland UI. Frame handles retain bytes/textures until release after GPU completion. */
typedef struct { uint32_t width, height, images, reserved; uint64_t revision; } TramesWaylandFrameInfo;
typedef struct {
    uint64_t kind, address, length, offset;
    uint32_t width, height, stride, alpha;
    int32_t x, y, scale; uint32_t transform;
} TramesWaylandImageInfo;
/* Viewporter geometry in surface-local units and normalized transformed UVs.
 * The original image ABI remains unchanged. v2 obtains both records under the
 * same retained-frame lookup, without copying pixels or taking another lock. */
typedef struct { uint32_t width, height; float source[4]; } TramesWaylandImageGeometry;
int32_t trames_session_wayland_status(uint64_t session, uint8_t *output, uint32_t capacity);
int32_t trames_session_wayland_command(uint64_t session, const uint8_t *json, uint32_t length);
uint64_t trames_session_wayland_frame_acquire(uint64_t session, uint64_t window);
int32_t trames_wayland_frame_info(uint64_t frame, TramesWaylandFrameInfo *output);
int32_t trames_wayland_frame_image(uint64_t frame, uint32_t index, TramesWaylandImageInfo *output);
int32_t trames_wayland_frame_image_v2(uint64_t frame, uint32_t index, TramesWaylandImageInfo *output, TramesWaylandImageGeometry *geometry);
int32_t trames_wayland_frame_release(uint64_t frame, uint32_t presented, uint32_t milliseconds);
#ifdef __cplusplus
}
#endif
#endif
