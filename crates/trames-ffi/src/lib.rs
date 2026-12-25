// SPDX-License-Identifier: GPL-3.0-or-later
//! Version 3 embedding ABI. Retained v1 functions keep their signatures/semantics.
//! All runtime/VFS objects stay on their owning worker. Only bounded byte copies
//! require unsafe code; callers own and keep their C buffers valid for each call.
#![recursion_limit = "1024"]
#[cfg(feature = "android")]
mod android_boot;
#[cfg(feature = "android")]
mod android_logcat;
mod clipboard;
mod guest_proxy;
mod host_memory;
mod session;
mod terminals;
mod wayland;
use session::{HostMount, HostTimezone, Options, Session, TransferOptions, QUEUE_LIMIT};
use std::{
    cell::RefCell,
    collections::BTreeMap,
    panic::{catch_unwind, AssertUnwindSafe},
    sync::{
        atomic::{AtomicU64, Ordering},
        Arc, Mutex, OnceLock,
    },
};
static REGISTRY: OnceLock<Mutex<BTreeMap<u64, Arc<Session>>>> = OnceLock::new();
static NEXT_HANDLE: AtomicU64 = AtomicU64::new(1);
thread_local! { static LAST_ERROR: RefCell<String> = const { RefCell::new(String::new()) }; }
fn error(message: impl ToString) -> i32 {
    LAST_ERROR.with(|e| *e.borrow_mut() = message.to_string().chars().take(4096).collect());
    -1
}
fn boundary(f: impl FnOnce() -> i32) -> i32 {
    catch_unwind(AssertUnwindSafe(f)).unwrap_or_else(|_| error("embedding ABI panicked"))
}
#[cfg(feature = "android")]
/// Explicit Android diagnostics. Blocks only the calling background queue;
/// logcat executes as an ordinary guest process on existing execution workers.
#[no_mangle]
pub extern "C" fn trames_session_android_logcat(handle: u64) -> i32 {
    boundary(|| {
        session(handle)
            .map_err(str::to_string)
            .and_then(|s| s.capture_android_logcat())
            .map(|()| 0)
            .unwrap_or_else(error)
    })
}
#[no_mangle]
pub extern "C" fn trames_session_web_proxy_port(handle: u64) -> i32 {
    boundary(|| {
        session(handle)
            .map_err(str::to_string)
            .and_then(|s| s.web_proxy_port())
            .map(i32::from)
            .unwrap_or_else(error)
    })
}
/// # Safety
/// `json` must be valid for `capacity` writable bytes when `capacity > 0`.
#[no_mangle]
pub unsafe extern "C" fn trames_session_listening_ports(
    handle: u64,
    json: *mut u8,
    capacity: u32,
) -> i32 {
    boundary(|| {
        session(handle)
            .map_err(str::to_string)
            .and_then(|s| s.listening_ports_json())
            .and_then(|bytes| unsafe { copy(json, capacity, &bytes) }.map_err(str::to_string))
            .unwrap_or_else(error)
    })
}
fn registry() -> &'static Mutex<BTreeMap<u64, Arc<Session>>> {
    REGISTRY.get_or_init(Mutex::default)
}
fn session(handle: u64) -> Result<Arc<Session>, &'static str> {
    registry()
        .lock()
        .map_err(|_| "handle registry unavailable")?
        .get(&handle)
        .cloned()
        .ok_or("invalid or closed session handle")
}
/// # Safety
/// A nonnull pointer must reference `length` readable bytes for the call. Null is
/// allowed only for a zero-length buffer. Buffer length is capped at 64 KiB.
unsafe fn bytes<'a>(pointer: *const u8, length: u32) -> Result<&'a [u8], &'static str> {
    if length as usize > QUEUE_LIMIT || (pointer.is_null() && length != 0) {
        return Err("invalid byte buffer");
    }
    if length == 0 {
        return Ok(&[]);
    }
    // SAFETY: the embedding caller guarantees a live readable buffer; length
    // and null checks above constrain the copied range.
    Ok(unsafe { std::slice::from_raw_parts(pointer, length as usize) })
}
/// # Safety
/// The caller must provide `capacity` writable bytes. Null is allowed only if
/// capacity is zero. No pointer is retained after this function returns.
unsafe fn copy(pointer: *mut u8, capacity: u32, source: &[u8]) -> Result<i32, &'static str> {
    if capacity as usize > QUEUE_LIMIT
        || source.len() > capacity as usize
        || (pointer.is_null() && capacity != 0)
    {
        return Err("output buffer too small or invalid");
    }
    if !source.is_empty() {
        // SAFETY: source is Rust-owned, destination is caller-owned and disjoint.
        unsafe {
            std::ptr::copy_nonoverlapping(source.as_ptr(), pointer, source.len());
        }
    }
    Ok(source.len() as i32)
}
#[no_mangle]
pub extern "C" fn trames_abi_version() -> u32 {
    3
}
/// Cold shared TOML codec for native configuration UIs; no runtime is started.
/// # Safety
/// Input/output follow the bounded caller-owned buffer contract of this ABI.
#[no_mangle]
pub unsafe extern "C" fn trames_environment_config(
    input: *const u8,
    length: u32,
    output: *mut u8,
    capacity: u32,
) -> i32 {
    boundary(|| {
        let result = (|| -> Result<i32, String> {
            use trames_distro::environment as model;
            let request: serde_json::Value =
                serde_json::from_slice(unsafe { bytes(input, length) }.map_err(str::to_string)?)
                    .map_err(|e| e.to_string())?;
            let action = request["action"]
                .as_str()
                .ok_or("configuration action required")?;
            let data = match action {
                "defaults" => {
                    let mut c =
                        model::Manifest::new(request["distribution"].as_str().unwrap_or("alpine"));
                    c.environment.name = request["name"].as_str().unwrap_or("").into();
                    c.environment.uuid = request["uuid"].as_str().unwrap_or("").into();
                    if let Some(mode) = request["init"].as_str() {
                        c.boot.mode = match mode {
                            "systemd" => model::Init::Systemd,
                            "shell" if c.environment.kind == trames_distro::boot::Target::Linux => {
                                model::Init::Shell
                            }
                            _ => c.boot.mode,
                        };
                    }
                    c.validate().map_err(|e| e.to_string())?;
                    model::encode(&c).map_err(|e| e.to_string())?.into_bytes()
                }
                "grant" => {
                    let auth = model::Authorization {
                        environment_uuid: request["uuid"]
                            .as_str()
                            .ok_or("environment UUID required")?
                            .into(),
                        grant: model::Grant {
                            clipboard: request["clipboard"].as_bool().unwrap_or(true),
                            host_ui: true,
                            files: true,
                            ..Default::default()
                        },
                    };
                    model::encode(&auth)
                        .map_err(|e| e.to_string())?
                        .into_bytes()
                }
                "decode" => serde_json::to_vec(
                    &model::Manifest::parse(request["toml"].as_str().ok_or("TOML is required")?)
                        .map_err(|e| e.to_string())?,
                )
                .map_err(|e| e.to_string())?,
                "encode" => {
                    let c: model::Manifest = serde_json::from_value(request["value"].clone())
                        .map_err(|e| e.to_string())?;
                    c.validate().map_err(|e| e.to_string())?;
                    model::encode(&c).map_err(|e| e.to_string())?.into_bytes()
                }
                "authorization-decode" => {
                    let auth: model::Authorization =
                        model::decode(request["toml"].as_str().ok_or("TOML is required")?)
                            .map_err(|e| e.to_string())?;
                    auth.for_environment(&auth.environment_uuid)
                        .map_err(|e| e.to_string())?;
                    serde_json::to_vec(&auth).map_err(|e| e.to_string())?
                }
                "authorization-encode" => {
                    let auth: model::Authorization =
                        serde_json::from_value(request["value"].clone())
                            .map_err(|e| e.to_string())?;
                    auth.for_environment(&auth.environment_uuid)
                        .map_err(|e| e.to_string())?;
                    model::encode(&auth)
                        .map_err(|e| e.to_string())?
                        .into_bytes()
                }
                _ => return Err("unknown configuration action".into()),
            };
            unsafe { copy(output, capacity, &data) }.map_err(str::to_string)
        })();
        result.unwrap_or_else(error)
    })
}
/// # Safety
/// `layer` is a live native CAMetalLayer configured on the UI main thread.
/// Its bounds/drawable size remain fixed while attached. Retained natively;
/// no guest address or arbitrary object may be passed to this entrypoint.
#[no_mangle]
pub unsafe extern "C" fn trames_session_display_attach(
    handle: u64,
    layer: *mut std::ffi::c_void,
    width: u32,
    height: u32,
) -> i32 {
    boundary(|| {
        (|| {
            let s = session(handle)?;
            unsafe { s.display.attach(layer, width, height) }?;
            Ok::<i32, &str>(0)
        })()
        .unwrap_or_else(error)
    })
}
#[no_mangle]
pub extern "C" fn trames_session_display_detach(handle: u64) -> i32 {
    boundary(|| {
        session(handle)
            .map(|s| {
                s.display.detach();
                0
            })
            .unwrap_or_else(error)
    })
}
/// # Safety
/// Same caller-owned bounded buffer contract as session_status.
#[no_mangle]
pub unsafe extern "C" fn trames_session_display_status(
    handle: u64,
    pointer: *mut u8,
    capacity: u32,
) -> i32 {
    boundary(|| {
        let result = (|| {
            let s = session(handle).map_err(str::to_string)?;
            let (width, height, presented) = s.display.info();
            let bytes = serde_json::to_vec(
                &serde_json::json!({"width":width,"height":height,"presented":presented}),
            )
            .map_err(|e| e.to_string())?;
            unsafe { copy(pointer, capacity, &bytes) }.map_err(str::to_string)
        })();
        result.unwrap_or_else(error)
    })
}
/// # Safety
/// See `bytes`. Native-authorized store path only. Serialize against new opens.
/// Returns 1 while a cancelled/live worker holds the store, 0 after deletion.
#[no_mangle]
pub unsafe extern "C" fn trames_environment_reset(pointer: *const u8, length: u32) -> i32 {
    #[derive(serde::Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Reset {
        store: std::path::PathBuf,
        store_owner_lock: Option<std::path::PathBuf>,
    }
    boundary(|| {
        let result = (|| {
            let options: Reset =
                serde_json::from_slice(unsafe { bytes(pointer, length) }.map_err(str::to_string)?)
                    .map_err(|e| e.to_string())?;
            if !options.store.is_absolute() || options.store.as_os_str().len() > 4096 {
                return Err("invalid store path".into());
            }
            let result = match options.store_owner_lock {
                Some(path) if path.is_absolute() && path.as_os_str().len() <= 4096 => {
                    trames_vfs::Vfs::reset_disk_with_owner_lock(options.store, &path)
                }
                Some(_) => return Err("invalid native store owner lock".into()),
                None => trames_vfs::Vfs::reset_disk(options.store),
            };
            match result {
                Ok(()) => Ok(0),
                Err(trames_vfs::Errno(16)) => Ok(1),
                Err(e) => Err(e.to_string()),
            }
        })();
        result.unwrap_or_else(error)
    })
}
/// # Safety
/// See `copy`. Returns one JSON request, 0 if none, -1 on error. A small buffer
/// never consumes a request. Call from the native consent broker, not the guest.
#[no_mangle]
pub unsafe extern "C" fn trames_session_bridge_poll(
    handle: u64,
    pointer: *mut u8,
    capacity: u32,
) -> i32 {
    boundary(|| {
        let result = (|| {
            // Validate the destination before claiming a request.
            unsafe { copy(pointer, capacity, &[]) }.map_err(str::to_string)?;
            let data = session(handle)
                .map_err(str::to_string)?
                .bridge
                .poll(capacity as usize)
                .map_err(|e| format!("Bridge errno {e}"))?;
            match data {
                Some(data) => unsafe { copy(pointer, capacity, &data) }.map_err(str::to_string),
                None => Ok(0),
            }
        })();
        result.unwrap_or_else(error)
    })
}
/// # Safety
/// See `bytes`. Completing a stale, cancelled or expired ticket fails. Exactly
/// one of result/error is required. Replies contain no retained native pointers.
#[no_mangle]
pub unsafe extern "C" fn trames_session_bridge_reply(
    handle: u64,
    pointer: *const u8,
    length: u32,
) -> i32 {
    boundary(|| {
        let result = (|| {
            session(handle)
                .map_err(str::to_string)?
                .bridge
                .reply(unsafe { bytes(pointer, length) }.map_err(str::to_string)?)
                .map_err(|e| format!("Bridge errno {e}"))
        })();
        result.map(|_| 0).unwrap_or_else(error)
    })
}
#[no_mangle]
pub extern "C" fn trames_session_bridge_active(handle: u64, ticket: u64) -> i32 {
    boundary(|| {
        session(handle)
            .map(|s| i32::from(s.bridge.active(ticket)))
            .unwrap_or_else(error)
    })
}
/// # Safety
/// See `bytes`. Blocking installation into an absent staging store; the native
/// adapter promotes it only after success. No worker retains the store lock.
#[no_mangle]
pub unsafe extern "C" fn trames_environment_install(pointer: *const u8, length: u32) -> i32 {
    boundary(|| {
        let result = (|| {
            let options: Options =
                serde_json::from_slice(unsafe { bytes(pointer, length) }.map_err(str::to_string)?)
                    .map_err(|e| e.to_string())?;
            session::install(options)
        })();
        result.map(|_| 0).unwrap_or_else(error)
    })
}
/// Cold installation only. The callback executes synchronously on the caller's
/// thread, owns no store/session handle, and must not unwind or reenter this
/// installer. Its JSON bytes and context are never retained after this call.
/// Returning zero cancels at the next bounded progress checkpoint.
/// # Safety
/// Input follows `bytes`; callback/context must remain valid until return.
#[no_mangle]
pub unsafe extern "C" fn trames_environment_install_progress(
    pointer: *const u8,
    length: u32,
    callback: Option<unsafe extern "C" fn(*const u8, u32, *mut std::ffi::c_void) -> i32>,
    context: *mut std::ffi::c_void,
) -> i32 {
    boundary(|| {
        let result = (|| {
            let options: Options =
                serde_json::from_slice(unsafe { bytes(pointer, length) }.map_err(str::to_string)?)
                    .map_err(|e| e.to_string())?;
            let mut report =
                |event: &trames_distro::progress::InstallProgress| -> std::io::Result<()> {
                    if let Some(callback) = callback {
                        let json = serde_json::to_vec(event)?;
                        // SAFETY: the caller keeps context/callback live for this
                        // synchronous invocation; json lives through the callback.
                        if unsafe { callback(json.as_ptr(), json.len() as u32, context) } == 0 {
                            // Read/copy helpers retry Interrupted; cancellation
                            // must leave those loops rather than consume more data.
                            return Err(std::io::Error::other("installation cancelled"));
                        }
                    }
                    Ok(())
                };
            session::install_with_progress(
                options,
                callback.map(|_| &mut report as &mut trames_distro::progress::Callback<'_>),
            )
        })();
        result.map(|_| 0).unwrap_or_else(error)
    })
}
#[cfg(feature = "android")]
/// # Safety
/// Input is a UTF-8 archive path (`bytes`); output follows `copy`. Returns zero
/// for a legacy rootfs, or JSON describing pinned upstream downloads. No I/O
/// worker/session is started and no caller pointer is retained.
#[no_mangle]
pub unsafe extern "C" fn trames_android_package_plan(
    pointer: *const u8,
    length: u32,
    output: *mut u8,
    capacity: u32,
) -> i32 {
    boundary(|| {
        let result = (|| {
            let path =
                std::str::from_utf8(unsafe { bytes(pointer, length) }.map_err(str::to_string)?)
                    .map_err(|e| e.to_string())?;
            let plan = trames_distro::android_package::plan(std::path::Path::new(path))
                .map_err(|e| e.to_string())?;
            let data = match plan {
                Some(plan) => serde_json::to_vec(&plan).map_err(|e| e.to_string())?,
                None => vec![],
            };
            unsafe { copy(output, capacity, &data) }.map_err(str::to_string)
        })();
        result.unwrap_or_else(error)
    })
}
/// # Safety
/// See `bytes`. The JSON configuration is copied, never retained by pointer.
#[no_mangle]
pub unsafe extern "C" fn trames_session_open(pointer: *const u8, length: u32) -> u64 {
    let result = catch_unwind(AssertUnwindSafe(|| -> Result<u64, String> {
        let config: Options =
            serde_json::from_slice(unsafe { bytes(pointer, length) }.map_err(str::to_string)?)
                .map_err(|e| e.to_string())?;
        let mut registry = registry()
            .lock()
            .map_err(|_| "handle registry unavailable")?;
        let handle = NEXT_HANDLE
            .try_update(Ordering::AcqRel, Ordering::Acquire, |n| n.checked_add(1))
            .map_err(|_| "session handles exhausted")?;
        let session = Session::start(config)?;
        registry.insert(handle, session);
        Ok(handle)
    }));
    match result {
        Ok(Ok(handle)) => handle,
        Ok(Err(e)) => {
            error(e);
            0
        }
        Err(_) => {
            error("embedding ABI panicked");
            0
        }
    }
}
/// # Safety
/// See `bytes`. Returns accepted bytes; retry the remaining bytes on backpressure.
#[no_mangle]
pub unsafe extern "C" fn trames_session_input(handle: u64, pointer: *const u8, length: u32) -> i32 {
    unsafe { trames_session_terminal_input(handle, 1, pointer, length) }
}
/// # Safety
/// Same bounded input buffer contract as session_input.
#[no_mangle]
pub unsafe extern "C" fn trames_session_terminal_input(
    handle: u64,
    terminal: u64,
    pointer: *const u8,
    length: u32,
) -> i32 {
    boundary(|| {
        let result = (|| {
            let data = unsafe { bytes(pointer, length) }?;
            let session = session(handle)?;
            let mut buffers = session
                .buffers
                .lock()
                .map_err(|_| "session lock unavailable")?;
            let b = buffers
                .terminals
                .get_mut(&terminal)
                .ok_or("invalid or closed terminal")?;
            if matches!(b.phase, "exited" | "failed") {
                return Err("terminal has exited");
            }
            let count = data.len().min(QUEUE_LIMIT - b.input.len());
            b.input.extend(&data[..count]);
            if count != 0 {
                session.console_revision[0].fetch_add(1, Ordering::Relaxed);
            }
            drop(buffers);
            if count != 0 {
                session.console_readiness.notify_locked();
                session.notify_host();
            }
            Ok::<_, &str>(count as i32)
        })();
        result.unwrap_or_else(error)
    })
}
/// # Safety
/// See `copy`. Output is drained only after a valid destination was supplied.
#[no_mangle]
pub unsafe extern "C" fn trames_session_output(
    handle: u64,
    pointer: *mut u8,
    capacity: u32,
) -> i32 {
    unsafe { trames_session_terminal_output(handle, 1, pointer, capacity) }
}
/// # Safety
/// Same bounded output buffer contract as session_output.
#[no_mangle]
pub unsafe extern "C" fn trames_session_terminal_output(
    handle: u64,
    terminal: u64,
    pointer: *mut u8,
    capacity: u32,
) -> i32 {
    boundary(|| {
        let result = (|| {
            let session = session(handle)?;
            let mut buffers = session
                .buffers
                .lock()
                .map_err(|_| "session lock unavailable")?;
            let b = buffers
                .terminals
                .get_mut(&terminal)
                .ok_or("invalid or closed terminal")?;
            let count = b.output.len().min(capacity as usize);
            let data: Vec<_> = b.output.iter().take(count).copied().collect();
            let count = unsafe { copy(pointer, capacity, &data) }?;
            b.output.drain(..count as usize);
            if count != 0 {
                session.console_revision[1].fetch_add(1, Ordering::Relaxed);
            }
            drop(buffers);
            if count != 0 {
                session.console_readiness.notify_locked();
                session.notify_host();
            }
            Ok::<_, &str>(count)
        })();
        result.unwrap_or_else(error)
    })
}
#[no_mangle]
pub extern "C" fn trames_session_resize(handle: u64, rows: u16, columns: u16) -> i32 {
    trames_session_terminal_resize(handle, 1, rows, columns)
}
#[no_mangle]
pub extern "C" fn trames_session_terminal_resize(
    handle: u64,
    terminal: u64,
    rows: u16,
    columns: u16,
) -> i32 {
    boundary(|| {
        if rows == 0 || columns == 0 || rows > 4096 || columns > 4096 {
            return error("invalid terminal size");
        }
        match session(handle) {
            Ok(s) => match s.buffers.lock() {
                Ok(mut b) => {
                    let Some(b) = b.terminals.get_mut(&terminal) else {
                        return error("invalid or closed terminal");
                    };
                    b.size = Some((rows, columns));
                    s.notify_host();
                    0
                }
                Err(_) => error("session lock unavailable"),
            },
            Err(e) => error(e),
        }
    })
}
/// Suspend only new GPU entries; CPU/terminal work remains schedulable for PiP.
#[no_mangle]
pub extern "C" fn trames_session_gpu_suspended(handle: u64, suspended: u32) -> i32 {
    boundary(|| match session(handle) {
        Ok(s) => {
            s.display.set_suspended(suspended != 0);
            0
        }
        Err(e) => error(e),
    })
}
#[no_mangle]
pub extern "C" fn trames_session_pause(handle: u64, paused: u32) -> i32 {
    boundary(|| match session(handle) {
        Ok(s) => {
            s.monotonic.set_paused(paused != 0);
            s.notify_host();
            0
        }
        Err(e) => error(e),
    })
}
/// Allocate a terminal in a multiple_terminals session. Opening is asynchronous;
/// status reports starting/running/exited/failed. IDs are never reused.
#[no_mangle]
pub extern "C" fn trames_session_terminal_open(handle: u64) -> u64 {
    let result = catch_unwind(AssertUnwindSafe(|| {
        let session = session(handle)?;
        if !session.multiple_terminals {
            return Err("multiple terminals are not enabled");
        }
        let mut b = session
            .buffers
            .lock()
            .map_err(|_| "session lock unavailable")?;
        if !matches!(b.status.phase, "starting" | "running") {
            return Err("session is not running");
        }
        let id = session
            .next_terminal
            .try_update(Ordering::Relaxed, Ordering::Relaxed, |id| id.checked_add(1))
            .map_err(|_| "terminal ID exhausted")?;
        b.terminals.insert(id, terminals::Channel::default());
        drop(b);
        session.notify_host();
        Ok(id)
    }));
    match result {
        Ok(Ok(id)) => id,
        Ok(Err(e)) => {
            error(e);
            0
        }
        Err(_) => {
            error("terminal ABI panicked");
            0
        }
    }
}
#[no_mangle]
pub extern "C" fn trames_session_terminal_close(handle: u64, terminal: u64) -> i32 {
    boundary(|| {
        let result = (|| {
            let session = session(handle)?;
            if !session.multiple_terminals {
                return Err("multiple terminals are not enabled");
            }
            session
                .buffers
                .lock()
                .map_err(|_| "session lock unavailable")?
                .terminals
                .remove(&terminal)
                .ok_or("invalid or closed terminal")?;
            session.notify_host();
            Ok::<_, &str>(0)
        })();
        result.unwrap_or_else(error)
    })
}
/// # Safety
/// Same bounded JSON output buffer contract as session_status.
#[no_mangle]
pub unsafe extern "C" fn trames_session_terminal_status(
    handle: u64,
    terminal: u64,
    pointer: *mut u8,
    capacity: u32,
) -> i32 {
    boundary(|| {
        let result = (|| {
            let session = session(handle).map_err(str::to_owned)?;
            let b = session
                .buffers
                .lock()
                .map_err(|_| "session lock unavailable")?;
            let channel = b
                .terminals
                .get(&terminal)
                .ok_or("invalid or closed terminal")?;
            let phase = if session.multiple_terminals {
                channel.phase
            } else {
                b.status.phase
            };
            let bytes=serde_json::to_vec(&serde_json::json!({"phase":phase,"error":channel.error,"exit_code":if session.multiple_terminals {None}else{b.status.exit_code}})).map_err(|e| e.to_string())?;
            unsafe { copy(pointer, capacity, &bytes) }.map_err(str::to_owned)
        })();
        result.unwrap_or_else(error)
    })
}
#[no_mangle]
pub extern "C" fn trames_session_transfer_begin(handle: u64) -> u64 {
    match catch_unwind(AssertUnwindSafe(|| {
        session(handle).map_err(str::to_string)?.begin_transfer()
    })) {
        Ok(Ok(token)) => token,
        Ok(Err(e)) => {
            error(e);
            0
        }
        Err(_) => {
            error("embedding ABI panicked");
            0
        }
    }
}
/// # Safety
/// JSON is a caller-owned readable buffer; see `bytes`. Runs on the guest coordinator.
#[no_mangle]
pub unsafe extern "C" fn trames_session_mount_host(
    handle: u64,
    pointer: *const u8,
    length: u32,
) -> i32 {
    boundary(|| {
        let result = (|| {
            let mount: HostMount =
                serde_json::from_slice(unsafe { bytes(pointer, length) }.map_err(str::to_string)?)
                    .map_err(|e| e.to_string())?;
            session(handle).map_err(str::to_string)?.mount_host(mount)
        })();
        result.map(|_| 0).unwrap_or_else(error)
    })
}
/// # Safety
/// JSON is a caller-owned readable buffer (`{"target":"/mnt/iPad/..."}`); see `bytes`.
#[no_mangle]
pub unsafe extern "C" fn trames_session_unmount_host(
    handle: u64,
    pointer: *const u8,
    length: u32,
) -> i32 {
    #[derive(serde::Deserialize)]
    #[serde(deny_unknown_fields)]
    struct UnmountRequest {
        target: String,
    }
    boundary(|| {
        let result = (|| {
            let request: UnmountRequest =
                serde_json::from_slice(unsafe { bytes(pointer, length) }.map_err(str::to_string)?)
                    .map_err(|e| e.to_string())?;
            session(handle)
                .map_err(str::to_string)?
                .unmount_host(request.target)
        })();
        result.map(|_| 0).unwrap_or_else(error)
    })
}
/// # Safety
/// JSON is a caller-owned readable buffer; see `bytes`. Runs on the guest coordinator.
#[no_mangle]
pub unsafe extern "C" fn trames_session_timezone(
    handle: u64,
    pointer: *const u8,
    length: u32,
) -> i32 {
    boundary(|| {
        let result = (|| {
            let timezone: HostTimezone =
                serde_json::from_slice(unsafe { bytes(pointer, length) }.map_err(str::to_string)?)
                    .map_err(|e| e.to_string())?;
            session(handle)
                .map_err(str::to_string)?
                .synchronize_timezone(timezone)
        })();
        result.map(|_| 0).unwrap_or_else(error)
    })
}
#[no_mangle]
pub extern "C" fn trames_session_transfer_cancel(handle: u64, token: u64) -> i32 {
    boundary(|| {
        session(handle)
            .map_err(str::to_string)
            .and_then(|s| s.cancel_transfer(token))
            .map(|_| 0)
            .unwrap_or_else(error)
    })
}
/// # Safety
/// See `copy`. Status is UTF-8 JSON, without a trailing NUL. Does not drain output.
#[no_mangle]
pub unsafe extern "C" fn trames_session_status(
    handle: u64,
    pointer: *mut u8,
    capacity: u32,
) -> i32 {
    boundary(|| {
        let result = (|| {
            let session = session(handle).map_err(str::to_string)?;
            session.notify_host();
            let b = session
                .buffers
                .lock()
                .map_err(|_| "session lock unavailable")?;
            let data = serde_json::to_vec(&b.status).map_err(|e| e.to_string())?;
            unsafe { copy(pointer, capacity, &data) }.map_err(str::to_string)
        })();
        result.unwrap_or_else(error)
    })
}
/// Explicit process memory snapshot, available before opening and after closing
/// a session. Runs on the caller and does not wake guest execution workers.
/// # Safety
/// See `copy`. Output is UTF-8 JSON without a trailing NUL.
#[no_mangle]
pub unsafe extern "C" fn trames_process_memory(pointer: *mut u8, capacity: u32) -> i32 {
    boundary(|| {
        let result = (|| {
            let memory = host_memory::process().map_err(|e| e.to_string())?;
            let data = serde_json::to_vec(&memory).map_err(|e| e.to_string())?;
            unsafe { copy(pointer, capacity, &data) }.map_err(str::to_string)
        })();
        result.unwrap_or_else(error)
    })
}
/// # Safety
/// See `bytes`. Blocking: call on a native transfer queue, never on the UI thread.
/// The host path must be authorized by the embedding app (Files security scope).
#[no_mangle]
pub unsafe extern "C" fn trames_session_transfer(
    handle: u64,
    pointer: *const u8,
    length: u32,
) -> i32 {
    boundary(|| {
        let result = (|| {
            let config: TransferOptions =
                serde_json::from_slice(unsafe { bytes(pointer, length) }.map_err(str::to_string)?)
                    .map_err(|e| e.to_string())?;
            session(handle).map_err(str::to_string)?.transfer(config)
        })();
        result.map(|_| 0).unwrap_or_else(error)
    })
}
/// Conditional foreground editor commit; returns the committed inode, or zero.
/// # Safety
/// Same input buffer contract and native host-path authorization as transfer.
#[no_mangle]
pub unsafe extern "C" fn trames_session_commit_edit(
    handle: u64,
    pointer: *const u8,
    length: u32,
) -> u64 {
    let result = catch_unwind(AssertUnwindSafe(|| {
        let config: TransferOptions =
            serde_json::from_slice(unsafe { bytes(pointer, length) }.map_err(str::to_string)?)
                .map_err(|e| e.to_string())?;
        if config.expected.is_none() || config.export || !config.replace {
            return Err("editor commit requires a conditional replacement".to_string());
        }
        session(handle).map_err(str::to_string)?.transfer(config)
    }));
    match result {
        Ok(Ok(inode)) => inode,
        Ok(Err(e)) => {
            error(e);
            0
        }
        Err(_) => {
            error("embedding ABI panicked");
            0
        }
    }
}
#[no_mangle]
pub extern "C" fn trames_session_close(handle: u64) -> i32 {
    boundary(|| {
        let removed = match registry().lock() {
            Ok(mut registry) => registry.remove(&handle),
            Err(_) => return error("handle registry unavailable"),
        };
        match removed {
            Some(s) => {
                s.display.detach();
                s.cancelled.store(true, Ordering::Release);
                s.console_readiness.notify_locked();
                s.notify_host();
                0
            }
            None => error("invalid or closed session handle"),
        }
    })
}
/// # Safety
/// See `copy`. Thread-local error text, without a trailing NUL. Read on the same
/// native thread as the failed ABI call. This function cannot consume the error.
#[no_mangle]
pub unsafe extern "C" fn trames_last_error(pointer: *mut u8, capacity: u32) -> i32 {
    boundary(|| {
        LAST_ERROR.with(|e| unsafe { copy(pointer, capacity, e.borrow().as_bytes()) }.unwrap_or(-1))
    })
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn installer_callback_runs_on_caller_and_cancels_before_creating_storage() {
        struct Observer {
            stages: Vec<String>,
            thread: std::thread::ThreadId,
            same_thread: bool,
        }
        unsafe extern "C" fn report(
            bytes: *const u8,
            count: u32,
            context: *mut std::ffi::c_void,
        ) -> i32 {
            // SAFETY: this test lends the live observer and ABI-owned JSON for
            // exactly this synchronous callback invocation.
            let observer = unsafe { &mut *context.cast::<Observer>() };
            observer.same_thread = std::thread::current().id() == observer.thread;
            let event: serde_json::Value = serde_json::from_slice(unsafe {
                std::slice::from_raw_parts(bytes, count as usize)
            })
            .unwrap();
            observer
                .stages
                .push(event["stage"].as_str().unwrap().into());
            0
        }
        let store =
            std::env::temp_dir().join(format!("trames-progress-test-{}", std::process::id()));
        assert!(!store.exists());
        let input=serde_json::to_vec(&serde_json::json!({"store":store,"rootfs":"/absent/archive","volume_total":1<<30,"volume_available":1<<30})).unwrap();
        let mut observer = Observer {
            stages: Vec::new(),
            thread: std::thread::current().id(),
            same_thread: false,
        };
        let result = unsafe {
            trames_environment_install_progress(
                input.as_ptr(),
                input.len() as u32,
                Some(report),
                (&mut observer as *mut Observer).cast(),
            )
        };
        assert_eq!(result, -1);
        assert_eq!(observer.stages, ["store"]);
        assert!(observer.same_thread);
        assert!(!store.exists());
    }
    #[test]
    fn abi_rejects_invalid_buffers_config_and_closed_handles() {
        assert_eq!(trames_abi_version(), 3);
        unsafe {
            assert_eq!(trames_session_open(std::ptr::null(), 1), 0);
            assert_eq!(trames_session_input(u64::MAX, std::ptr::null(), 0), -1);
            assert_eq!(trames_session_output(u64::MAX, std::ptr::null_mut(), 1), -1);
            assert_eq!(trames_session_open(b"{}".as_ptr(), 2), 0);
            let mut error = [0; 8192];
            assert!(trames_last_error(error.as_mut_ptr(), error.len() as u32) > 0);
        }
        assert_eq!(trames_session_close(u64::MAX), -1);
    }
}

#[cfg(test)]
mod environment_config_tests {
    use super::*;
    fn codec(value: serde_json::Value) -> Result<Vec<u8>, String> {
        let input = serde_json::to_vec(&value).unwrap();
        let mut output = vec![0u8; 65536];
        let n = unsafe {
            trames_environment_config(
                input.as_ptr(),
                input.len() as u32,
                output.as_mut_ptr(),
                output.len() as u32,
            )
        };
        if n < 0 {
            Err(LAST_ERROR.with(|e| e.borrow().clone()))
        } else {
            output.truncate(n as usize);
            Ok(output)
        }
    }
    #[test]
    fn native_ui_uses_the_shared_toml_model_without_starting_a_session() {
        let text=codec(serde_json::json!({"action":"defaults","name":"work","distribution":"android","uuid":"e478757e-f5ab-40d9-aa62-d048b27da7a3"})).unwrap();
        let config: serde_json::Value = serde_json::from_slice(
            &codec(serde_json::json!({"action":"decode","toml":String::from_utf8(text).unwrap()}))
                .unwrap(),
        )
        .unwrap();
        assert_eq!(config["boot"]["mode"], "android");
        assert_eq!(config["network"]["mode"], "host");
        assert!(codec(serde_json::json!({"action":"encode","value":config})).is_ok());
        let decoded =
            codec(serde_json::json!({"action":"decode","toml":"[resources]\ncpuz=4"})).unwrap();
        let manifest: serde_json::Value = serde_json::from_slice(&decoded).unwrap();
        assert_eq!(manifest["resources"]["cpus"], "all");
        assert!(manifest["resources"].get("cpuz").is_none());
        assert!(
            codec(serde_json::json!({"action":"decode","toml":"[resources]\ncpus=0"})).is_err()
        );
    }
    #[test]
    fn host_authorizations_use_original_boolean_codec_and_do_not_accept_config_files() {
        let uuid = "e478757e-f5ab-40d9-aa62-d048b27da7a3";
        let text = codec(serde_json::json!({"action":"authorization-encode","value":{
            "environment_uuid":uuid,"grant":{"clipboard":true,"files":false}
        }}))
        .unwrap();
        let value:serde_json::Value=serde_json::from_slice(&codec(serde_json::json!({"action":"authorization-decode","toml":String::from_utf8(text).unwrap()})).unwrap()).unwrap();
        assert_eq!(value["grant"]["clipboard"], true);
        assert_eq!(value["grant"]["files"], false);
        assert!(codec(serde_json::json!({"action":"authorization-encode","value":{"environment_uuid":uuid,"grant":{"clipboard":0}}})).is_err());
        assert!(codec(serde_json::json!({"action":"authorization-decode","toml":"version=1\n[environment]\nname='test'"})).is_err());
    }
}
