// SPDX-License-Identifier: GPL-3.0-or-later
#![deny(unsafe_op_in_unsafe_fn)]
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    fs::{self, File, OpenOptions},
    io::{self, Read, Seek, Write},
    path::PathBuf,
    sync::{
        atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering},
        mpsc, Arc, Mutex,
    },
    time::{Duration, Instant},
};
use trames_core::{Runtime, RuntimeError, Terminal};
use trames_linux::{GuestOutput, OutputFd, TerminalEvent};
use trames_vfs::{DiskOptions, NetworkMode, Vfs, VolumeSpace};
#[path = "session_edit.rs"]
mod edit;
#[path = "session_export.rs"]
mod export;
#[path = "session_import.rs"]
mod import;

pub const QUEUE_LIMIT: usize = trames_distro::terminals::QUEUE_LIMIT;
static WORKERS: AtomicUsize = AtomicUsize::new(0);
pub(crate) fn worker_count() -> usize {
    WORKERS.load(Ordering::Relaxed)
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Options {
    pub store: PathBuf,
    pub environment_config: Option<String>,
    pub environment_grants: Option<String>,
    pub rootfs: Option<PathBuf>,
    #[serde(default = "default_distro")]
    pub distro: String,
    #[serde(default)]
    pub target: trames_distro::boot::Target,
    pub rootfs_sha256: Option<String>,
    #[cfg(feature = "android")]
    pub android_images: Option<PathBuf>,
    #[serde(default = "default_init")]
    pub init: String,
    pub command: Option<Vec<String>>,
    pub debian_setup: Option<DebianSetup>,
    pub musl_libc: Option<PathBuf>,
    #[cfg(feature = "android")]
    pub bionic_bundle: Option<PathBuf>,
    pub glibc_bundle: Option<PathBuf>,
    pub volume_total: u64,
    pub volume_available: u64,
    #[serde(default = "default_rows")]
    pub rows: u16,
    #[serde(default = "default_columns")]
    pub columns: u16,
    #[serde(default = "default_network")]
    pub network: String,
    pub budget_bytes: Option<u64>,
    pub memory_budget_bytes: Option<usize>,
    pub process_memory_budget_bytes: Option<usize>,
    #[serde(default)]
    pub pure_accelerator: bool,
    #[serde(default)]
    pub native_bsearch: bool,
    #[serde(default)]
    pub native_allocator: bool,
    #[serde(default)]
    pub vulkan_accelerator: bool,
    #[serde(default)]
    pub wayland: bool,
    pub xwayland_launcher: Option<PathBuf>,
    #[serde(default)]
    pub multiple_terminals: bool,
    pub vulkan_icd: Option<PathBuf>,
    pub video_driver: Option<PathBuf>,
    pub audio_plugin: Option<PathBuf>,
    pub timezone: Option<HostTimezone>,
    #[serde(default)]
    pub initially_paused: bool,
    #[serde(default)]
    pub trace_syscalls: bool,
    pub store_owner_lock: Option<PathBuf>,
    #[serde(default)]
    pub host_mounts: Vec<HostMount>,
}
#[derive(Deserialize, Clone, Debug)]
#[serde(deny_unknown_fields)]
pub struct HostMount {
    pub target: String,
    pub host: PathBuf,
    #[serde(default)]
    pub readonly: bool,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DebianSetup {
    pub packages: String,
    #[serde(default)]
    pub systemd: bool,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct HostTimezone {
    pub identifier: String,
    pub data: Vec<u8>,
}
fn apply_host_mounts(vfs: &mut Vfs, mounts: &[HostMount]) -> Result<(), String> {
    if mounts.is_empty() {
        return Ok(());
    }
    #[cfg(unix)]
    {
        for mount in mounts {
            let target = normalize_host_mount_target(&mount.target)?;
            let mut prefix = String::new();
            for segment in target.split('/').filter(|s| !s.is_empty()) {
                prefix.push('/');
                prefix.push_str(segment);
                match vfs.mkdir_at(trames_vfs::AT_FDCWD, prefix.as_bytes(), 0o755) {
                    Ok(()) | Err(trames_vfs::Errno(17)) => {}
                    Err(e) => {
                        return Err(format!("create mount point {prefix}: {e:?}"));
                    }
                }
            }
            vfs.mount_host(target.as_bytes(), &mount.host, mount.readonly)
                .map_err(|e| format!("mount {} at {target}: {e:?}", mount.host.display()))?;
        }
        Ok(())
    }
    #[cfg(not(unix))]
    {
        let _ = vfs;
        Err("host directory mounts require a Unix host".into())
    }
}

fn remove_host_mount(vfs: &mut Vfs, target: &str) -> Result<(), String> {
    #[cfg(unix)]
    {
        let normalized = normalize_host_mount_target(target)?;
        match vfs.unmount_host_authorized(normalized.as_bytes()) {
            Ok(())
            | Err(trames_vfs::Errno(1))
            | Err(trames_vfs::Errno(2))
            | Err(trames_vfs::Errno(22)) => {
                // Clean up the empty mountpoint directory (and empty /mnt/iPad parent)
                // so unmounted folders do not leave stale directories under /mnt.
                let _ = vfs.unlink_at(trames_vfs::AT_FDCWD, normalized.as_bytes(), true);
                if let Some((parent, _)) = normalized.rsplit_once('/') {
                    if parent == "/mnt/iPad" {
                        let _ = vfs.unlink_at(trames_vfs::AT_FDCWD, parent.as_bytes(), true);
                    }
                }
                Ok(())
            }
            Err(trames_vfs::Errno(16)) => Err(format!("mount point {normalized} is busy (EBUSY)")),
            Err(e) => Err(format!("unmount {normalized}: {e:?}")),
        }
    }
    #[cfg(not(unix))]
    {
        let _ = (vfs, target);
        Err("host directory mounts require a Unix host".into())
    }
}

fn normalize_host_mount_target(target: &str) -> Result<String, String> {
    if !target.starts_with('/') || target.contains('\0') {
        return Err(format!("invalid host mount target: {target}"));
    }
    let mut parts = Vec::new();
    for segment in target.split('/') {
        if segment.is_empty() {
            continue;
        }
        if segment == "." || segment == ".." {
            return Err(format!(
                "host mount target cannot traverse segments: {target}"
            ));
        }
        parts.push(segment);
    }
    if parts.is_empty() {
        return Err("host mount target cannot be root /".into());
    }
    Ok(format!("/{}", parts.join("/")))
}

fn apply_host_timezone(
    vfs: &mut Vfs,
    target: trames_distro::boot::Target,
    timezone: &HostTimezone,
) -> Result<(), String> {
    // Android owns its timezone through its property service and tzdata APEX.
    // Linux TZif injection must not write through Android's /etc -> /system/etc.
    if target == trames_distro::boot::Target::Android {
        return Ok(());
    }
    trames_distro::synchronize_timezone(vfs, &timezone.identifier, &timezone.data)
        .map_err(|e| format!("install Linux timezone: {e}"))
}
enum Command {
    Transfer(Transfer),
    Timezone(HostTimezone, mpsc::SyncSender<Result<(), String>>),
    MountHost(HostMount, mpsc::SyncSender<Result<(), String>>),
    UnmountHost(String, mpsc::SyncSender<Result<(), String>>),
    #[cfg(feature = "android")]
    AndroidLogcat(mpsc::SyncSender<Result<Arc<trames_linux::HostProcess>, String>>),
}
pub fn install(options: Options) -> Result<(), String> {
    install_with_progress(options, None)
}
pub fn install_with_progress<'a>(
    options: Options,
    callback: Option<&'a mut trames_distro::progress::Callback<'a>>,
) -> Result<(), String> {
    if !options.store.is_absolute() || options.store.exists() {
        return Err("installation requires an absent absolute staging directory".into());
    }
    let archive = options.rootfs.as_ref().ok_or("rootfs archive required")?;
    let mut progress = trames_distro::progress::Reporter::new(callback);
    progress
        .event("store", "", 0, 0, 0)
        .map_err(|e| e.to_string())?;
    let mut vfs = open_store(&options)?;
    progress
        .event("store_ready", "", 0, 0, 0)
        .map_err(|e| e.to_string())?;
    install_image_with_progress(&options, archive, &mut vfs, &mut progress)?;
    progress
        .event("complete", "", 0, 0, 0)
        .map_err(|e| e.to_string())?;
    Ok(())
}
fn default_distro() -> String {
    "alpine".into()
}
fn default_init() -> String {
    "shell".into()
}
fn install_image(
    options: &Options,
    archive: &std::path::Path,
    vfs: &mut Vfs,
) -> Result<(), String> {
    install_image_with_progress(
        options,
        archive,
        vfs,
        &mut trames_distro::progress::Reporter::new(None),
    )
}
fn install_image_with_progress(
    options: &Options,
    archive: &std::path::Path,
    vfs: &mut Vfs,
    progress: &mut trames_distro::progress::Reporter<'_>,
) -> Result<(), String> {
    progress
        .event("archive", &options.distro, 0, 0, 0)
        .map_err(|e| e.to_string())?;
    let mut reader = File::open(archive).map_err(|e| e.to_string())?;
    match options.distro.as_str() {
        "alpine" => {
            trames_distro::install_alpine(&mut reader, vfs).map_err(|e| e.to_string())?;
        }
        "debian" => {
            trames_distro::install_debian(&mut reader, vfs).map_err(|e| e.to_string())?;
        }
        #[cfg(feature = "android")]
        "android"
            if trames_distro::android_package::plan(archive)
                .map_err(|e| e.to_string())?
                .is_some() =>
        {
            let images = options
                .android_images
                .as_deref()
                .ok_or("Android upstream image cache is required")?;
            trames_distro::android_package::install_with_progress(
                archive,
                images,
                vfs,
                options.rootfs_sha256.as_deref(),
                progress,
            )
            .map_err(|e| e.to_string())?;
        }
        #[cfg(feature = "android")]
        "custom" | "android" => {
            trames_distro::rootfs::install(archive, vfs, options.rootfs_sha256.as_deref())
                .map_err(|e| e.to_string())?;
        }
        #[cfg(not(feature = "android"))]
        "custom" => {
            trames_distro::rootfs::install(archive, vfs, options.rootfs_sha256.as_deref())
                .map_err(|e| e.to_string())?;
        }
        _ => return Err("unsupported distribution".into()),
    }
    progress
        .event("validate", &options.distro, 0, 0, 0)
        .map_err(|e| e.to_string())?;
    #[cfg(feature = "android")]
    if options.target == trames_distro::boot::Target::Android {
        trames_distro::android::validate_image(vfs).map_err(|e| e.to_string())?;
    } else {
        trames_distro::rootfs::validate_command(vfs, &["/bin/sh".into()])
            .map_err(|e| e.to_string())?;
        trames_distro::systemd::renew_identity(vfs).map_err(|e| e.to_string())?;
    }
    #[cfg(not(feature = "android"))]
    {
        if options.target != trames_distro::boot::Target::Linux {
            return Err("unsupported environment target".into());
        }
        trames_distro::rootfs::validate_command(vfs, &["/bin/sh".into()])
            .map_err(|e| e.to_string())?;
        trames_distro::systemd::renew_identity(vfs).map_err(|e| e.to_string())?;
    }
    if let Some(libc) = &options.musl_libc {
        if options.distro == "alpine" {
            trames_distro::install_musl(&mut File::open(libc).map_err(|e| e.to_string())?, vfs)
                .map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}
fn memory_limits(options: &Options) -> Result<trames_core::MemoryLimits, String> {
    trames_core::MemoryLimits::configured(
        options.process_memory_budget_bytes,
        options.memory_budget_bytes,
    )
    .map_err(|e| e.to_string())
}
fn configured_memory_limits(
    options: &Options,
    config: Option<&trames_distro::environment::Manifest>,
) -> Result<trames_core::MemoryLimits, String> {
    configured_memory_limits_with_cap(options, config, crate::host_memory::ios_safe_guest_limit())
}

fn configured_memory_limits_with_cap(
    options: &Options,
    config: Option<&trames_distro::environment::Manifest>,
    host_safe_cap: Option<usize>,
) -> Result<trames_core::MemoryLimits, String> {
    let limits = match config {
        None => memory_limits(options)?,
        Some(config) => {
            let size = config
                .resources
                .memory_limit
                .as_deref()
                .unwrap_or(&config.resources.memory);
            match trames_distro::environment::memory_mib(size).map_err(|e| e.to_string())? {
                None => trames_core::MemoryLimits::host_managed(),
                Some(mib) => {
                    let bytes = usize::try_from(mib)
                        .ok()
                        .and_then(|n| n.checked_mul(1 << 20))
                        .ok_or("memory size overflow")?;
                    trames_core::MemoryLimits {
                        total: bytes,
                        per_process: bytes,
                    }
                }
            }
        }
    };
    let clamped = crate::host_memory::clamp_guest_limits(limits, host_safe_cap);
    clamped.validate().map_err(|e| e.to_string())?;
    Ok(clamped)
}
fn default_rows() -> u16 {
    24
}

fn default_columns() -> u16 {
    80
}
fn default_network() -> String {
    "host".into()
}
#[derive(Clone, Serialize)]
pub struct Status {
    pub phase: &'static str,
    pub error: Option<String>,
    pub exit_code: Option<u8>,
    pub budget_bytes: u64,
    pub used_bytes: u64,
    pub available_bytes: u64,
    pub volume_total_bytes: u64,
    pub node_limit: usize,
    pub nodes_used: usize,
}
pub struct Buffers {
    pub(crate) terminals: BTreeMap<u64, crate::terminals::Channel>,
    pub status: Status,
}
pub struct Session {
    pub display: trames_core::VulkanDisplay,
    pub wayland: Mutex<Option<trames_wayland::Server>>,
    pub bridge: trames_bridge::Broker,
    pub buffers: Mutex<Buffers>,
    pub console_revision: [AtomicU64; 2],
    pub console_readiness: Arc<trames_vfs::Readiness>,
    host_wake: std::sync::OnceLock<Arc<trames_linux::HostWake>>,
    pub cancelled: AtomicBool,
    pub monotonic: trames_shared::monotonic::Monotonic,
    pub multiple_terminals: bool,
    target: trames_distro::boot::Target,
    pub next_terminal: AtomicU64,
    commands: mpsc::SyncSender<Command>,
    transfers: Mutex<BTreeMap<u64, TransferTicket>>,
    next_transfer: AtomicU64,
    #[cfg(feature = "android")]
    diagnostic_busy: AtomicBool,
    #[cfg(feature = "android")]
    diagnostic_launch: Mutex<crate::android_logcat::LaunchQueue>,
    root_network: Mutex<Option<trames_net::Network>>,
    web_proxy: Mutex<Option<crate::guest_proxy::GuestProxy>>,
}
impl trames_vfs::ReadinessDriver for Session {
    fn notification_only(&self) -> bool {
        true
    }
    fn attach(&self, _: Arc<trames_vfs::HostEvents>) -> io::Result<()> {
        Ok(())
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TransferOptions {
    pub guest: String,
    pub host: PathBuf,
    pub export: bool,
    #[serde(default)]
    pub token: u64,
    pub maximum_bytes: Option<u64>,
    #[serde(default)]
    pub replace: bool,
    pub expected: Option<TransferVersion>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TransferVersion {
    pub inode: u64,
    pub sha256: String,
    pub replacement_sha256: String,
}
struct Transfer {
    options: TransferOptions,
    result: mpsc::SyncSender<Result<u64, String>>,
    cancelled: Arc<AtomicBool>,
}
struct TransferTicket {
    cancelled: Arc<AtomicBool>,
    claimed: bool,
}
struct WorkerPermit;
impl Drop for WorkerPermit {
    fn drop(&mut self) {
        WORKERS.fetch_sub(1, Ordering::AcqRel);
    }
}
impl Session {
    pub fn notify_host(&self) {
        if let Some(wake) = self.host_wake.get() {
            wake.notify();
        }
    }
    pub fn web_proxy_port(&self) -> Result<u16, String> {
        let mut guard = self
            .web_proxy
            .lock()
            .map_err(|_| "web proxy lock poisoned")?;
        if let Some(proxy) = guard.as_ref() {
            return Ok(proxy.port());
        }
        let network = self
            .root_network
            .lock()
            .map_err(|_| "network lock poisoned")?
            .clone()
            .ok_or_else(|| "session network is not ready".to_string())?;
        let proxy = crate::guest_proxy::GuestProxy::start(network)?;
        let port = proxy.port();
        *guard = Some(proxy);
        Ok(port)
    }
    pub fn listening_ports_json(&self) -> Result<Vec<u8>, String> {
        let network = self
            .root_network
            .lock()
            .map_err(|_| "network lock poisoned")?
            .clone();
        let endpoints = network
            .as_ref()
            .map(crate::guest_proxy::listening_tcp_endpoints)
            .unwrap_or_default();
        serde_json::to_vec(&endpoints).map_err(|e| e.to_string())
    }
    pub fn start(options: Options) -> Result<Arc<Self>, String> {
        if !options.store.is_absolute()
            || options.store.as_os_str().len() > 4096
            || options
                .rootfs
                .as_ref()
                .is_some_and(|p| !p.is_absolute() || p.as_os_str().len() > 4096)
            || options
                .musl_libc
                .as_ref()
                .is_some_and(|p| !p.is_absolute() || p.as_os_str().len() > 4096)
            || options
                .store_owner_lock
                .as_ref()
                .is_some_and(|p| !p.is_absolute() || p.as_os_str().len() > 4096)
            || options.rows == 0
            || options.columns == 0
            || options.rows > 4096
            || options.columns > 4096
            || options.volume_total == 0
            || options.volume_available > options.volume_total
            || !matches!(
                options.network.as_str(),
                "off" | "loopback" | "outbound" | "full" | "host" | "none"
            )
        {
            return Err("invalid session configuration".into());
        }
        memory_limits(&options)?;
        WORKERS
            .try_update(Ordering::AcqRel, Ordering::Acquire, |n| {
                (n < 8).then_some(n + 1)
            })
            .map_err(|_| "session worker limit reached")?;
        let permit = WorkerPermit;
        let (commands, receiver) = mpsc::sync_channel(8);
        let session = Arc::new(Self {
            console_revision: Default::default(),
            console_readiness: Arc::default(),
            host_wake: Default::default(),
            display: trames_core::VulkanDisplay::default(),
            wayland: Mutex::new(None),
            bridge: trames_bridge::Broker::default(),
            buffers: Mutex::new(Buffers {
                terminals: BTreeMap::from([(
                    1,
                    crate::terminals::Channel {
                        size: Some((options.rows, options.columns)),
                        ..Default::default()
                    },
                )]),
                status: Status {
                    phase: "starting",
                    error: None,
                    exit_code: None,
                    budget_bytes: 0,
                    used_bytes: 0,
                    available_bytes: 0,
                    volume_total_bytes: options.volume_total,
                    node_limit: 0,
                    nodes_used: 0,
                },
            }),
            cancelled: AtomicBool::new(false),
            monotonic: trames_shared::monotonic::Monotonic::session(true, options.initially_paused),
            multiple_terminals: options.multiple_terminals,
            target: options.target,
            next_terminal: AtomicU64::new(2),
            commands,
            transfers: Mutex::new(BTreeMap::new()),
            next_transfer: AtomicU64::new(1),
            #[cfg(feature = "android")]
            diagnostic_busy: AtomicBool::new(false),
            #[cfg(feature = "android")]
            diagnostic_launch: Mutex::new(Default::default()),
            root_network: Mutex::new(None),
            web_proxy: Mutex::new(None),
        });
        let driver: Arc<dyn trames_vfs::ReadinessDriver> = session.clone();
        session
            .console_readiness
            .set_driver(Arc::downgrade(&driver));
        let worker_session = session.clone();
        std::thread::Builder::new()
            .name("trames-local".into())
            .spawn(move || {
                let _permit = permit;
                let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    run(options, worker_session.clone(), receiver)
                }));
                let mut buffers = worker_session
                    .buffers
                    .lock()
                    .unwrap_or_else(|p| p.into_inner());
                match result {
                    Ok(Ok(code)) => {
                        buffers.status.phase = "exited";
                        buffers.status.exit_code = Some(code);
                    }
                    _ if worker_session.cancelled.load(Ordering::Acquire) => {
                        buffers.status.phase = "cancelled"
                    }
                    Ok(Err(error)) => {
                        buffers.status.phase = "failed";
                        buffers.status.error = Some(error.chars().take(4096).collect());
                    }
                    Err(_) => {
                        buffers.status.phase = "failed";
                        buffers.status.error = Some("local runtime panicked".into());
                    }
                }
            })
            .map_err(|e| e.to_string())?;
        Ok(session)
    }
    #[cfg(feature = "android")]
    pub fn capture_android_logcat(&self) -> Result<(), String> {
        if self.target != trames_distro::boot::Target::Android {
            return Err("Android diagnostics require an Android environment".into());
        }
        if self.diagnostic_busy.swap(true, Ordering::Acquire) {
            return Err("Android diagnostics are already running".into());
        }
        struct Busy<'a>(&'a AtomicBool);
        impl Drop for Busy<'_> {
            fn drop(&mut self) {
                self.0.store(false, Ordering::Release);
            }
        }
        let _busy = Busy(&self.diagnostic_busy);
        let began = Instant::now();
        let timeout = Duration::from_secs(45);
        let (response, receiver) = mpsc::sync_channel(1);
        self.commands
            .try_send(Command::AndroidLogcat(response))
            .map_err(|_| "local session is busy or closed")?;
        self.notify_host();
        let process = receiver
            .recv_timeout(timeout)
            .map_err(|_| "Android logcat launch timed out or session closed")??;
        crate::android_logcat::wait(&process, timeout.saturating_sub(began.elapsed()))
    }
    pub fn begin_transfer(&self) -> Result<u64, String> {
        let mut transfers = self.transfers.lock().map_err(|_| "transfer lock failed")?;
        if transfers.len() >= 8 {
            return Err("transfer limit reached".into());
        }
        let token = self
            .next_transfer
            .try_update(Ordering::AcqRel, Ordering::Acquire, |n| n.checked_add(1))
            .map_err(|_| "transfer tokens exhausted")?;
        transfers.insert(
            token,
            TransferTicket {
                cancelled: Arc::new(AtomicBool::new(false)),
                claimed: false,
            },
        );
        Ok(token)
    }
    pub fn mount_host(&self, mount: HostMount) -> Result<(), String> {
        let (response, receiver) = mpsc::sync_channel(1);
        self.commands
            .try_send(Command::MountHost(mount, response))
            .map_err(|_| "local session is busy or closed")?;
        self.notify_host();
        loop {
            if self.cancelled.load(Ordering::Acquire) {
                return Err("session cancelled".into());
            }
            match receiver.recv_timeout(Duration::from_millis(50)) {
                Ok(result) => return result,
                Err(mpsc::RecvTimeoutError::Timeout) => {}
                Err(_) => return Err("local session closed".into()),
            }
        }
    }
    pub fn unmount_host(&self, target: String) -> Result<(), String> {
        let (response, receiver) = mpsc::sync_channel(1);
        self.commands
            .try_send(Command::UnmountHost(target, response))
            .map_err(|_| "local session is busy or closed")?;
        self.notify_host();
        loop {
            if self.cancelled.load(Ordering::Acquire) {
                return Err("session cancelled".into());
            }
            match receiver.recv_timeout(Duration::from_millis(50)) {
                Ok(result) => return result,
                Err(mpsc::RecvTimeoutError::Timeout) => {}
                Err(_) => return Err("local session closed".into()),
            }
        }
    }
    pub fn synchronize_timezone(&self, timezone: HostTimezone) -> Result<(), String> {
        if self.target == trames_distro::boot::Target::Android {
            return Ok(());
        }
        let (response, receiver) = mpsc::sync_channel(1);
        self.commands
            .try_send(Command::Timezone(timezone, response))
            .map_err(|_| "local session is busy or closed")?;
        self.notify_host();
        loop {
            if self.cancelled.load(Ordering::Acquire) {
                return Err("session cancelled".into());
            }
            match receiver.recv_timeout(Duration::from_millis(50)) {
                Ok(result) => return result,
                Err(mpsc::RecvTimeoutError::Timeout) => {}
                Err(_) => return Err("local session closed".into()),
            }
        }
    }
    pub fn cancel_transfer(&self, token: u64) -> Result<(), String> {
        let transfers = self.transfers.lock().map_err(|_| "transfer lock failed")?;
        let flag = transfers.get(&token).ok_or("invalid transfer token")?;
        flag.cancelled.store(true, Ordering::Release);
        drop(transfers);
        self.console_readiness.notify_locked();
        self.notify_host();
        Ok(())
    }
    pub fn transfer(&self, options: TransferOptions) -> Result<u64, String> {
        let token = options.token;
        let flag = if token == 0 {
            Arc::new(AtomicBool::new(false))
        } else {
            let mut transfers = self.transfers.lock().map_err(|_| "transfer lock failed")?;
            let ticket = transfers.get_mut(&token).ok_or("invalid transfer token")?;
            if ticket.claimed {
                return Err("transfer token already used".into());
            }
            ticket.claimed = true;
            ticket.cancelled.clone()
        };
        let result = self.transfer_inner(options, flag);
        if token != 0 {
            self.transfers
                .lock()
                .map_err(|_| "transfer lock failed")?
                .remove(&token);
        }
        result
    }
    fn transfer_inner(
        &self,
        options: TransferOptions,
        cancelled: Arc<AtomicBool>,
    ) -> Result<u64, String> {
        if cancelled.load(Ordering::Acquire) {
            return Err("transfer cancelled".into());
        }
        if !options.guest.starts_with('/')
            || options.guest.len() > 4096
            || options.guest.contains('\0')
            || !options.host.is_absolute()
            || options.host.as_os_str().len() > 4096
        {
            return Err("invalid transfer path".into());
        }
        let (result, response) = mpsc::sync_channel(1);
        self.commands
            .try_send(Command::Transfer(Transfer {
                options,
                result,
                cancelled: cancelled.clone(),
            }))
            .map_err(|_| "local session is busy or closed")?;
        self.notify_host();
        loop {
            if self.cancelled.load(Ordering::Acquire) || cancelled.load(Ordering::Acquire) {
                return Err("session cancelled".into());
            }
            match response.recv_timeout(Duration::from_millis(50)) {
                Ok(result) => return result,
                Err(mpsc::RecvTimeoutError::Timeout) => {}
                Err(_) => return Err("local session closed".into()),
            }
        }
    }
}
fn prepare_guest_defaults(vfs: &mut Vfs, network: &str, distro: &str) -> Result<(), String> {
    trames_distro::systemd::ensure_machine_identity(vfs).map_err(|e| e.to_string())?;
    let resolver = if network == "loopback" {
        b"nameserver 127.0.0.53\n".as_slice()
    } else {
        b"nameserver 169.254.0.53\n".as_slice()
    };
    for (path, bytes) in [
        (b"/root/.trames".as_slice(), b"Trames\n".as_slice()),
        (b"/etc/resolv.conf".as_slice(), resolver),
    ] {
        let old_managed_dns = path == b"/etc/resolv.conf"
            && vfs
                .open_at(trames_vfs::AT_FDCWD, path, 0, 0)
                .is_ok_and(|fd| {
                    let data = vfs.read(fd, 256).unwrap_or_default();
                    let _ = vfs.close(fd);
                    data != bytes
                        && (matches!(
                            data.as_slice(),
                            b"nameserver 10.0.0.1\nnameserver fd00::1\n"
                                | b"nameserver 10.0.0.1\n"
                                | b"nameserver 127.0.0.53\n"
                                | b"nameserver 169.254.0.53\n"
                        ) || (distro == "debian"
                            && data == b"# https://1.1.1.1 (privacy-focused, highly-available DNS service)\nnameserver 1.1.1.1\nnameserver 1.0.0.1\n"))
                });
        if old_managed_dns {
            let fd = vfs
                .open_at(trames_vfs::AT_FDCWD, path, 1, 0)
                .map_err(|e| e.to_string())?;
            let result = vfs.write(fd, bytes).and_then(|written| {
                if written != bytes.len() {
                    return Err(trames_vfs::Errno(5));
                }
                vfs.truncate_fd(fd, bytes.len() as u64)
            });
            let close = vfs.close(fd);
            result.and(close).map_err(|e| e.to_string())?;
        } else if vfs.stat_at(trames_vfs::AT_FDCWD, path).is_err() {
            vfs.import_file(path, bytes.to_vec())
                .map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}
fn control_policy(
    config: &trames_distro::environment::Manifest,
    authorization: Option<&trames_distro::environment::Authorization>,
) -> Result<trames_bridge::Policy, String> {
    let denied = trames_distro::environment::Grant::default();
    let grant = match authorization {
        Some(auth) => auth
            .for_environment(&config.environment.uuid)
            .map_err(|e| e.to_string())?,
        None => &denied,
    };
    let effective = grant.effective(&config.interop);
    // Platform support intersects host grants. iPad cannot execute host commands.
    Ok(trames_bridge::Policy::new(
        effective.host_ui.enabled,
        false,
        effective.files.enabled,
        false,
        false,
    )
    .with_clipboard(effective.clipboard.enabled))
}

#[cfg(test)]
mod control_policy_tests {
    use super::*;
    use trames_bridge::Channel;
    use trames_distro::environment::{Authorization, Grant, Manifest};
    #[test]
    fn explicit_environment_memory_replaces_legacy_global_defaults() {
        let options: Options = serde_json::from_value(serde_json::json!({
            "store":"unused", "volume_total":1u64<<30, "volume_available":1u64<<30,
            "memory_budget_bytes":1u64<<30,"process_memory_budget_bytes":512u64<<20
        }))
        .unwrap();
        let mut config = Manifest::new("debian");
        assert!(configured_memory_limits(&options, Some(&config))
            .unwrap()
            .is_host_managed());
        config.resources.memory = "2GiB".into();
        let limits = configured_memory_limits(&options, Some(&config)).unwrap();
        assert_eq!(limits.total, 2usize << 30);
        assert_eq!(limits.per_process, 2usize << 30);
        config.resources.memory_limit = Some("768MiB".into());
        assert_eq!(
            configured_memory_limits(&options, Some(&config))
                .unwrap()
                .total,
            768usize << 20
        );
        assert_eq!(
            configured_memory_limits(&options, None)
                .unwrap()
                .per_process,
            512usize << 20
        );
        // With an iOS host safety cap, auto and oversized budgets clamp cleanly.
        let auto_capped = configured_memory_limits_with_cap(
            &options,
            Some(&Manifest::new("debian")),
            Some(1536usize << 20),
        )
        .unwrap();
        assert_eq!(auto_capped.total, 1536usize << 20);
        assert_eq!(auto_capped.per_process, 1536usize << 20);
        let manual_capped =
            configured_memory_limits_with_cap(&options, Some(&config), Some(512usize << 20))
                .unwrap();
        assert_eq!(manual_capped.total, 512usize << 20);
        assert_eq!(manual_capped.per_process, 512usize << 20);
    }

    #[test]
    fn clipboard_needs_a_matching_independent_host_grant() {
        let mut config = Manifest::default();
        config.environment.uuid = "2615675a-e07a-42b5-a87d-777a678103e1".into();
        assert!(!control_policy(&config, None)
            .unwrap()
            .allows(Channel::Clipboard));
        let auth = Authorization {
            environment_uuid: config.environment.uuid.clone(),
            grant: Grant {
                clipboard: true,
                host_exec: true,
                host_cli: true,
                ..Default::default()
            },
        };
        let policy = control_policy(&config, Some(&auth)).unwrap();
        assert!(policy.allows(Channel::Clipboard));
        assert!(!policy.allows(Channel::HostControl));
        assert!(!policy.allows(Channel::HostExec));
        config.interop.clipboard.enabled = false;
        assert!(!control_policy(&config, Some(&auth))
            .unwrap()
            .allows(Channel::Clipboard));
        config.environment.uuid.clear();
        assert!(control_policy(&config, Some(&auth)).is_err());
    }
}

fn open_store(options: &Options) -> Result<Vfs, String> {
    let disk = DiskOptions {
        volume_space: Some(VolumeSpace {
            total_bytes: options.volume_total,
            available_bytes: options.volume_available,
        }),
        ..DiskOptions::default()
    };
    match &options.store_owner_lock {
        Some(path) if path.is_absolute() && path.as_os_str().len() <= 4096 => {
            Vfs::open_disk_with_owner_lock(&options.store, disk, path)
        }
        Some(_) => return Err("invalid native store owner lock".into()),
        None => Vfs::open_disk(&options.store, disk),
    }
    .map_err(|e| e.to_string())
}
fn run(
    mut options: Options,
    session: Arc<Session>,
    commands: mpsc::Receiver<Command>,
) -> Result<u8, String> {
    #[cfg(feature = "android")]
    let android = options.target == trames_distro::boot::Target::Android;
    #[cfg(not(feature = "android"))]
    let android = {
        if options.target != trames_distro::boot::Target::Linux {
            return Err("unsupported environment target".into());
        }
        false
    };
    #[cfg(feature = "android")]
    if android
        && (options.init != "shell"
            || options.command.is_some()
            || options.multiple_terminals
            || options.debian_setup.is_some())
    {
        return Err(
            "Android owns its init and desktop; use a separate maintenance session for commands"
                .into(),
        );
    }
    if !matches!(options.init.as_str(), "shell" | "systemd") {
        return Err("init must be shell or systemd".into());
    }
    if options.init == "systemd" && (options.command.is_some() || options.debian_setup.is_some()) {
        return Err("use shell mode for maintenance commands".into());
    }
    if (options.command.is_some() || options.debian_setup.is_some()) && options.multiple_terminals {
        return Err("maintenance commands require a single terminal".into());
    }
    let mut vfs = open_store(&options)?;
    if let Some(budget) = options.budget_bytes {
        let mut limits = trames_vfs::StorageLimits::disk();
        limits.file_bytes = budget;
        vfs.set_storage_limits(limits).map_err(|e| e.to_string())?;
    }
    vfs.attach_bridge(session.bridge.clone());
    // First installation uses a new store chosen by the native adapter. A partial
    // failed installation is never promoted to the active environment directory.
    if vfs
        .open_executable(if android {
            b"/system/bin/init"
        } else {
            b"/bin/sh"
        })
        .is_err()
    {
        let archive = options
            .rootfs
            .as_ref()
            .ok_or("rootfs archive is required for first installation")?;
        install_image(&options, archive, &mut vfs)?;
    }
    trames_distro::environment::install_cli_for(&mut vfs, options.target)
        .map_err(|e| format!("install guest CLI: {e}"))?;
    use trames_distro::environment as model;
    let mut defaults = model::Manifest::new(&options.distro);
    let authorization = options
        .environment_grants
        .as_deref()
        .map(model::decode::<model::Authorization>)
        .transpose()
        .map_err(|e| e.to_string())?;
    if let Some(auth) = &authorization {
        defaults.environment.uuid = auth.environment_uuid.clone();
    }
    let manifest = if let Some(text) = &options.environment_config {
        Some(model::Manifest::with_defaults(text, &defaults).map_err(|e| e.to_string())?)
    } else {
        model::guest(&mut vfs, &defaults)
            .map_err(|e| e.to_string())?
            .map(|mut config| {
                // Guest declarations cannot replace the host authorization identity.
                config.environment = defaults.environment.clone();
                config.image = defaults.image.clone();
                config
            })
    };
    let mut cpu_count = None;
    let mut login = None;
    if let Some(config) = &manifest {
        config
            .kernel
            .apply(&vfs)
            .map_err(|e| format!("kernel configuration: {e}"))?;
        if config.environment.kind != options.target {
            return Err("environment type differs from the installed image".into());
        }
        options.network = match config.network.mode {
            model::NetworkMode::Host => "host",
            model::NetworkMode::None => "none",
            model::NetworkMode::Bridge => "bridge",
        }
        .into();
        if config.network.mode == model::NetworkMode::Bridge {
            return Err(
                "select a host-provided Trames bridge attachment before starting this environment"
                    .into(),
            );
        }
        cpu_count = Some(
            config
                .resources
                .cpus
                .resolve(std::thread::available_parallelism().map_or(1, usize::from))
                .map_err(|e| e.to_string())?,
        );
        options.pure_accelerator = config
            .components
            .thunking
            .resolve(true)
            .map_err(|e| e.to_string())?;
        options.native_bsearch = options.pure_accelerator;
        options.native_allocator = options.pure_accelerator;
        options.vulkan_accelerator = config
            .components
            .vulkan
            .resolve(options.vulkan_icd.is_some())
            .map_err(|e| e.to_string())?;
        options.wayland = config.display.windows;
        if options.command.is_none() && options.debian_setup.is_none() {
            options.init = if config.boot.mode == model::Init::Systemd {
                "systemd"
            } else {
                "shell"
            }
            .into();
            login = Some(config.session.clone());
        }
        if !config.mounts.is_empty() {
            return Err("iPad shared folders require a platform security-scoped attachment".into());
        }
        session
            .bridge
            .configure(control_policy(config, authorization.as_ref())?)
            .map_err(|e| format!("host capability policy: {e}"))?;
        let denied = model::Grant::default();
        let grant = authorization
            .as_ref()
            .map(|a| a.for_environment(&config.environment.uuid))
            .transpose()
            .map_err(|e| e.to_string())?
            .unwrap_or(&denied);
        session
            .bridge
            .describe(model::control_info(config, grant, "ipados"))
            .map_err(|e| format!("host control metadata: {e}"))?;
    } else {
        session
            .bridge
            .configure(Default::default())
            .map_err(|e| e.to_string())?;
    }
    let guest_memory_limits = configured_memory_limits(&options, manifest.as_ref())?;
    if session.cancelled.load(Ordering::Acquire) {
        return Err("session cancelled".into());
    }
    #[cfg(feature = "android")]
    if android {
        if let Some(bundle) = &options.bionic_bundle {
            trames_distro::bionic::install(bundle, &mut vfs, options.pure_accelerator)
                .map_err(|e| format!("prepare Android Bionic: {e}"))?;
        }
        trames_distro::android::prepare(&mut vfs)
            .map_err(|e| format!("prepare Android boot: {e}"))?;
        crate::android_boot::interpreter_timeouts(&mut vfs)?;
    }
    if !android {
        if let Some(bundle) = &options.glibc_bundle {
            trames_distro::glibc::install_if_supported(bundle, &mut vfs, options.pure_accelerator)
                .map_err(|e| format!("prepare Debian glibc: {e}"))?;
        }
    }
    if options.distro == "alpine" {
        if let Some(libc) = &options.musl_libc {
            trames_distro::install_musl(
                &mut File::open(libc).map_err(|e| e.to_string())?,
                &mut vfs,
            )
            .map_err(|e| e.to_string())?;
        }
    }
    let init_monitor = if options.init == "systemd" {
        Some(trames_distro::systemd::prepare(&mut vfs).map_err(|e| e.to_string())?)
    } else {
        None
    };
    let session_cfg = login.clone().unwrap_or_default();
    let native_terminals = if options.multiple_terminals && init_monitor.is_some() {
        Some(crate::terminals::NativeTerminals::for_systemd_launcher(
            &mut vfs,
            &trames_distro::terminals::launcher_for_session(&session_cfg),
        )?)
    } else {
        None
    };
    // Before Wayland publishes its socket or any terminal/service can run.
    // Mounts belong to this kernel session, shared by all its local terminals.
    if !android {
        trames_distro::boot::prepare_runtime_mounts(&mut vfs)
            .map_err(|error| format!("prepare runtime tmpfs: {error}"))?;
        prepare_guest_defaults(&mut vfs, &options.network, &options.distro)?;
    }
    apply_host_mounts(&mut vfs, &options.host_mounts)?;
    vfs.chdir(if android { b"/" } else { b"/root" })
        .map_err(|e| e.to_string())?;
    // Bundled Mesa/Xwayland adapters target musl. Keep glibc rootfs loaders
    // and libraries intact; their own Wayland clients still use this server.
    let bundled_musl = vfs.open_executable(trames_distro::MUSL_LOADER).is_ok();
    let video_accelerator = manifest
        .as_ref()
        .map(|c| c.components.vaapi.resolve(true))
        .transpose()
        .map_err(|e| e.to_string())?
        .unwrap_or(options.vulkan_accelerator);
    let mut bundled_video = false;
    if video_accelerator && bundled_musl {
        if let Some(path) = &options.video_driver {
            trames_distro::install_vaapi_driver(
                &mut File::open(path).map_err(|e| e.to_string())?,
                &mut vfs,
            )
            .map_err(|e| format!("install VA-API driver: {e}"))?;
            for name in [
                "libavcodec.so.61",
                "libavutil.so.59",
                "libswresample.so.5",
                "libswscale.so.8",
            ] {
                trames_distro::install_video_codec(
                    &mut File::open(path.with_file_name(name)).map_err(|e| e.to_string())?,
                    &mut vfs,
                    name,
                )
                .map_err(|e| format!("install video codec: {e}"))?;
            }
            bundled_video = true;
        }
    }
    let mut zink_egl = false;
    if options.vulkan_accelerator {
        if let Some(path) = &options.vulkan_icd {
            if bundled_musl {
                trames_distro::install_vulkan_icd(
                    &mut File::open(path).map_err(|e| e.to_string())?,
                    &mut vfs,
                )
                .map_err(|e| format!("install Vulkan ICD: {e}"))?;
                match File::open(path.with_file_name("libEGL.so.1")) {
                    Ok(mut reader) => {
                        // Mesa's private frontend/Gallium ABI must match. A lone
                        // frontend can initialize EGL then crash during drawing.
                        let mut gallium = File::open(path.with_file_name("libgallium-25.1.9.so"))
                            .map_err(|e| format!("read paired Mesa Gallium: {e}"))?;
                        trames_distro::install_zink_gallium(&mut gallium, &mut vfs)
                            .map_err(|e| format!("install Mesa Gallium: {e}"))?;
                        trames_distro::install_zink_egl(&mut reader, &mut vfs)
                            .map_err(|e| format!("install Mesa EGL: {e}"))?;
                        zink_egl = true;
                    }
                    Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                    Err(e) => return Err(format!("read bundled Mesa EGL: {e}")),
                }
            } else if !android
                && (vfs.open_executable(b"/lib/ld-linux-aarch64.so.1").is_ok()
                    || vfs
                        .open_executable(b"/usr/lib/aarch64-linux-gnu/ld-linux-aarch64.so.1")
                        .is_ok())
            {
                let glibc_icd = path.with_file_name("libtrames_vulkan_icd_glibc.so");
                match File::open(&glibc_icd) {
                    Ok(mut reader) => {
                        trames_distro::install_vulkan_icd(&mut reader, &mut vfs)
                            .map_err(|e| format!("install glibc Vulkan ICD: {e}"))?;
                    }
                    Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                    Err(e) => return Err(format!("read bundled glibc Vulkan ICD: {e}")),
                }
            }
        }
    }
    let audio_output = manifest.as_ref().is_some_and(|c| c.components.audio);
    let audio_input = manifest.as_ref().is_some_and(|c| c.components.audio_input);
    if (audio_output || audio_input) && !android {
        if let Some(path) = &options.audio_plugin {
            if bundled_musl {
                trames_distro::install_alsa_plugin(
                    &mut File::open(path).map_err(|e| e.to_string())?,
                    &mut vfs,
                    false,
                )
                .map_err(|e| format!("install ALSA plugin: {e}"))?;
            } else if vfs.open_executable(b"/lib/ld-linux-aarch64.so.1").is_ok()
                || vfs
                    .open_executable(b"/usr/lib/aarch64-linux-gnu/ld-linux-aarch64.so.1")
                    .is_ok()
            {
                let glibc_plugin = path.with_file_name("libasound_module_pcm_trames_glibc.so");
                match File::open(&glibc_plugin) {
                    Ok(mut reader) => {
                        trames_distro::install_alsa_plugin(&mut reader, &mut vfs, true)
                            .map_err(|e| format!("install glibc ALSA plugin: {e}"))?;
                    }
                    Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                    Err(e) => return Err(format!("read bundled glibc ALSA plugin: {e}")),
                }
            }
        }
    }
    if let Some(timezone) = &options.timezone {
        apply_host_timezone(&mut vfs, options.target, timezone)?;
    }
    let mode = match options.network.as_str() {
        "off" | "none" => NetworkMode::Off,
        "loopback" => NetworkMode::Loopback,
        "outbound" => NetworkMode::Outbound,
        "full" | "host" => NetworkMode::Full,
        _ => return Err("invalid network mode".into()),
    };
    if android {
        vfs.configure_managed_uplink(mode)
    } else {
        vfs.configure_network(mode)
    }
    .map_err(|e| e.to_string())?;
    if let Ok(mut guard) = session.root_network.lock() {
        *guard = Some(vfs.root_network());
    }
    let resolved_login = (!android).then(|| model::resolve_login(&mut vfs, &session_cfg));
    #[cfg(feature = "android")]
    let mut environment: Vec<String> = if android {
        trames_distro::android::environment()
    } else {
        let info = resolved_login.as_ref().unwrap();
        vec![
            format!("HOME={}", info.home),
            format!("USER={}", info.user),
            format!("LOGNAME={}", info.user),
            format!("SHELL={}", info.shell),
            "PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin".into(),
            "TERM=xterm-256color".into(),
            "LANG=C.UTF-8".into(),
        ]
    };
    #[cfg(not(feature = "android"))]
    let mut environment: Vec<String> = {
        let info = resolved_login.as_ref().unwrap();
        vec![
            format!("HOME={}", info.home),
            format!("USER={}", info.user),
            format!("LOGNAME={}", info.user),
            format!("SHELL={}", info.shell),
            "PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin".into(),
            "TERM=xterm-256color".into(),
            "LANG=C.UTF-8".into(),
        ]
    };
    if zink_egl {
        environment.extend([
            "GALLIUM_DRIVER=zink".into(),
            "MESA_LOADER_DRIVER_OVERRIDE=zink".into(),
            "LIBGL_KOPPER_WAYLAND_NO_DRM=true".into(),
            "mesa_glthread=false".into(),
            "VK_DRIVER_FILES=/usr/share/vulkan/icd.d/trames.json".into(),
        ]);
    }
    if bundled_video {
        environment.extend([
            "LIBVA_DRIVER_NAME=trames".into(),
            "LIBVA_DRIVERS_PATH=/usr/local/lib/dri".into(),
            "TRAMES_VIDEO_BITSTREAM_V1=1".into(),
        ]);
    }
    if options.wayland {
        if let Some(ref path) = options.xwayland_launcher.as_ref().filter(|_| bundled_musl) {
            trames_distro::install_xwayland_launcher(
                &mut File::open(path).map_err(|e| e.to_string())?,
                &mut vfs,
            )
            .map_err(|e| e.to_string())?;
            // Only expose the native transport with this session's authorized
            // Vulkan + matching EGL adapter. No dependence on user apk paths.
            if zink_egl {
                match File::open(path.with_file_name("Xwayland-native")) {
                    Ok(mut reader) => {
                        trames_distro::install_xwayland_native(&mut reader, &mut vfs)
                            .map_err(|e| format!("install native Xwayland: {e}"))?;
                    }
                    Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                    Err(e) => return Err(format!("read bundled Xwayland: {e}")),
                }
            }
        }
        let directory = if android {
            "/run/trames-wayland"
        } else {
            "/run/user/0"
        };
        let server = vfs
            .enable_wayland(directory.as_bytes())
            .map_err(|e| e.to_string())?;
        // Native app windows supply chrome; embedded Android keeps its own UI.
        server
            .server_side_decorations(!android)
            .map_err(|e| e.to_string())?;
        #[cfg(feature = "android")]
        if android {
            trames_distro::android::display(&mut vfs, directory.as_bytes())
                .map_err(|e| e.to_string())?;
        }
        if session.bridge.enabled(trames_bridge::Channel::Clipboard) {
            server
                .attach_clipboard(Arc::new(crate::clipboard::Clipboard::new(&session)))
                .map_err(|e| e.to_string())?;
        }
        *session
            .wayland
            .lock()
            .map_err(|_| "Wayland lock unavailable")? = Some(server);
        environment.extend([
            format!("XDG_RUNTIME_DIR={directory}"),
            "WAYLAND_DISPLAY=wayland-0".into(),
            "XDG_SESSION_TYPE=wayland".into(),
            "GDK_BACKEND=wayland".into(),
            "DISPLAY=:0".into(),
            "XMODIFIERS=@im=trames".into(),
        ]);
        if !android {
            environment.push(trames_wayland::NATIVE_DECORATION_ENV.into());
        }
    }
    #[cfg(feature = "android")]
    let android_argv = android.then(trames_distro::android::command);
    #[cfg(not(feature = "android"))]
    let android_argv: Option<Vec<String>> = None;
    let argv = if let Some(cmd) = android_argv {
        cmd
    } else if init_monitor.is_some() {
        environment.extend([
            "container=trames".into(),
            "NOTIFY_SOCKET=/run/host/notify".into(),
        ]);
        if options.wayland {
            trames_distro::systemd::file(&mut vfs, b"/run/systemd/system/console-getty.service.d/70-wayland.conf", format!("[Service]\nEnvironment=XDG_RUNTIME_DIR=/run/user/0 WAYLAND_DISPLAY=wayland-0 XDG_SESSION_TYPE=wayland GDK_BACKEND=wayland DISPLAY=:0 {}\n", if android { "" } else { trames_wayland::NATIVE_DECORATION_ENV }).as_bytes()).map_err(|e|e.to_string())?;
        }
        if bundled_video {
            trames_distro::systemd::file(&mut vfs, b"/run/systemd/system/console-getty.service.d/70-video.conf", b"[Service]\nEnvironment=LIBVA_DRIVER_NAME=trames LIBVA_DRIVERS_PATH=/usr/local/lib/dri TRAMES_VIDEO_BITSTREAM_V1=1\n").map_err(|e|e.to_string())?;
        }
        vec![
            "/usr/lib/systemd/systemd".into(),
            "--system".into(),
            "--unit=multi-user.target".into(),
        ]
    } else if let Some(setup) = options.debian_setup {
        if options.distro != "debian" {
            return Err("Debian setup requires a Debian environment".into());
        }
        vec![
            "/bin/sh".into(),
            "-ec".into(),
            trames_distro::packages::debian_script(&setup.packages, setup.systemd)?,
        ]
    } else if let Some(command) = options.command {
        command
    } else if options.multiple_terminals {
        vec![
            "/bin/sh".into(),
            "-c".into(),
            trames_distro::terminals::launcher_for_session(&session_cfg),
        ]
    } else {
        resolved_login
            .as_ref()
            .map(|info| info.argv.clone())
            .unwrap_or_else(|| vec!["/bin/sh".into(), "-l".into()])
    };
    trames_distro::rootfs::validate_command(&mut vfs, &argv).map_err(|e| e.to_string())?;
    let executable = vfs
        .open_executable(argv.first().ok_or("empty Linux command")?.as_bytes())
        .map_err(|e| e.to_string())?;
    if let Some(info) = &resolved_login {
        if !android && init_monitor.is_none() {
            vfs.chdir(info.cwd.as_bytes()).map_err(|e| e.to_string())?;
        }
    }
    let mut runtime = Runtime::load_file_with_options(
        executable,
        &argv,
        &environment,
        vfs,
        trames_core::RuntimeOptions {
            memory_limits: guest_memory_limits,
            pure_accelerator: options.pure_accelerator,
            native_bsearch: options.native_bsearch,
            native_allocator: options.native_allocator,
            vulkan_accelerator: options.vulkan_accelerator,
            video_accelerator,
            audio_output,
            audio_input,
        },
    )
    .map_err(|e| e.to_string())?;
    if let Some(config) = &manifest {
        runtime
            .cpu
            .set_interpreter_data_tlb(config.flags.interpreter_data_tlb);
        runtime
            .cpu
            .set_interpreter_cooperative(config.flags.interpreter_cooperative);
        runtime
            .cpu
            .set_interpreter_cached_extensions(config.flags.interpreter_cached_extensions);
        runtime
            .cpu
            .set_interpreter_fusion(config.flags.interpreter_fusion);
        runtime
            .cpu
            .set_native_stub_fusion(config.flags.native_stub_fusion);
    }
    if let Some(cpus) = cpu_count {
        runtime.cpu_count = cpus;
    }
    #[cfg(feature = "android")]
    if android {
        runtime.linux.task_limit = trames_distro::android::TASK_LIMIT;
    }
    runtime.linux.trace = options.trace_syscalls;
    let mut terminal = Terminal::default();
    runtime.vulkan_display = session.display.clone();
    terminal.resize(options.rows, options.columns);
    if !android {
        runtime
            .enable_terminal(terminal)
            .map_err(|e| e.to_string())?;
    }
    let mut io = Adapter {
        session: session.clone(),
        commands,
        snapshot_at: Instant::now(),
        terminals: native_terminals,
        init_monitor,
        pending: None,
        host_files: None,
        host_active: None,
    };
    io.snapshot(&runtime.linux.vfs);
    session
        .buffers
        .lock()
        .map_err(|_| "session lock failed")?
        .status
        .phase = "running";
    let result = runtime.run(&mut io, u64::MAX);
    if let Ok(mut guard) = session.web_proxy.lock() {
        *guard = None;
    }
    if let Ok(mut guard) = session.root_network.lock() {
        *guard = None;
    }
    runtime.linux.vfs.finish_network();
    runtime.linux.vfs.close_all();
    io.snapshot(&runtime.linux.vfs);
    result.map(|e| e.code).map_err(|e| match e {
        RuntimeError::Cancelled => "session cancelled".into(),
        _ => e.to_string(),
    })
}
struct Adapter {
    session: Arc<Session>,
    commands: mpsc::Receiver<Command>,
    snapshot_at: Instant,
    terminals: Option<crate::terminals::NativeTerminals>,
    pending: Option<Command>,
    host_files: Option<Arc<trames_linux::FileLayouts>>,
    host_active: Option<Arc<AtomicBool>>,
    init_monitor: Option<trames_distro::systemd::Monitor>,
}
impl Adapter {
    // Accepted host work uses the already bound original file executor.
    fn progress_commands(&mut self, vfs: &Vfs) -> io::Result<()> {
        if self
            .host_active
            .as_ref()
            .is_some_and(|done| !done.load(Ordering::Acquire))
        {
            return Ok(());
        }
        self.host_active = None;
        if self.pending.is_none() {
            self.pending = self.commands.try_recv().ok();
        }
        let Some(command) = self.pending.take() else {
            return Ok(());
        };
        if self.host_files.is_none() {
            self.pending = Some(command);
            return Err(io::Error::other("host file executor is not bound"));
        }
        let context = vfs.host_files_context();
        let resources = if matches!(command, Command::Transfer(_)) {
            context
                .cgroup_task(context.process_context())
                .map(|task| task.resource_context())
                .unwrap_or_default()
        } else {
            // Host configuration/diagnostic actions have no originating Linux
            // TID. Restore explicit native resources instead of inheriting an
            // arbitrary guest task from the existing file worker.
            trames_vfs::CgroupResourceContext::default()
        };
        let export = match &command {
            Command::Transfer(t) if t.options.export => {
                match context.host_export(t.options.guest.as_bytes()) {
                    Ok(export) => Some(export),
                    Err(error) => {
                        fail_command(command, error.to_string());
                        return Ok(());
                    }
                }
            }
            _ => None,
        };
        let edit = match &command {
            Command::Transfer(t) if !t.options.export && t.options.expected.is_some() => {
                match context.host_edit(t.options.guest.as_bytes()) {
                    Ok(edit) => Some(edit),
                    Err(error) => {
                        fail_command(
                            command,
                            match error.0 {
                                18 => "edited path is covered by another filesystem; copy retained"
                                    .into(),
                                21 => {
                                    "edited Linux path is no longer a regular file; copy retained"
                                        .into()
                                }
                                _ => error.to_string(),
                            },
                        );
                        return Ok(());
                    }
                }
            }
            _ => None,
        };
        let done = Arc::new(AtomicBool::new(false));
        self.host_active = Some(done.clone());
        self.host_files
            .as_ref()
            .unwrap()
            .submit_host(Box::new(HostCommand {
                vfs: context,
                command,
                resources,
                layouts: Arc::downgrade(self.host_files.as_ref().unwrap()),
                import: None,
                export: None,
                edit: None,
                access: HostAccess { export, edit },
                completion: HostCompletion {
                    session: self.session.clone(),
                    done,
                },
            }));
        Ok(())
    }
    fn execute(session: &Session, vfs: &mut Vfs, command: Command) {
        match command {
            Command::Transfer(_) => unreachable!("transfers use their retained host work"),
            Command::Timezone(timezone, response) => {
                let result = apply_host_timezone(vfs, session.target, &timezone);
                Self::snapshot_session(session, vfs);
                let _ = response.send(result);
            }
            Command::MountHost(mount, response) => {
                let result = apply_host_mounts(vfs, &[mount]);
                let _ = response.send(result);
            }
            Command::UnmountHost(target, response) => {
                let result = remove_host_mount(vfs, &target);
                let _ = response.send(result);
            }
            #[cfg(feature = "android")]
            Command::AndroidLogcat(response) => {
                let result = crate::android_logcat::prepare(vfs).and_then(|launch| {
                    let process = launch.process.clone();
                    let mut pending = session
                        .diagnostic_launch
                        .lock()
                        .map_err(|_| "diagnostic queue unavailable")?;
                    pending.insert(launch)?;
                    session.notify_host();
                    Ok(process)
                });
                let _ = response.send(result);
            }
        }
    }
    fn snapshot(&self, vfs: &Vfs) {
        Self::snapshot_session(&self.session, vfs);
    }
    fn snapshot_session(session: &Session, vfs: &Vfs) {
        let capacity = vfs.capacity();
        let mut b = session.buffers.lock().unwrap_or_else(|p| p.into_inner());
        b.status.budget_bytes = capacity.budget_bytes;
        b.status.used_bytes = capacity.used_bytes;
        b.status.available_bytes = capacity.available_bytes;
        b.status.node_limit = capacity.node_limit;
        b.status.nodes_used = capacity.nodes_used;
    }
}

struct HostCompletion {
    session: Arc<Session>,
    done: Arc<AtomicBool>,
}
impl Drop for HostCompletion {
    fn drop(&mut self) {
        self.done.store(true, Ordering::Release);
        self.session.console_readiness.notify_locked();
        self.session.notify_host();
    }
}
#[derive(Default)]
struct HostAccess {
    export: Option<trames_vfs::HostExport>,
    edit: Option<trames_vfs::HostEdit>,
}
struct HostCommand {
    vfs: Vfs,
    command: Command,
    access: HostAccess,
    completion: HostCompletion,
    resources: trames_vfs::CgroupResourceContext,
    layouts: std::sync::Weak<trames_linux::FileLayouts>,
    import: Option<import::State>,
    export: Option<export::State>,
    edit: Option<edit::State>,
}
impl trames_linux::HostFileTask for HostCommand {
    fn layout(&self) -> Option<Arc<trames_linux::HostFileLayout>> {
        self.edit
            .as_ref()
            .map(edit::State::layout)
            .or_else(|| self.export.as_ref().map(export::State::layout))
            .or_else(|| {
                self.access
                    .export
                    .as_ref()
                    .map(|export| export.layout())
                    .or_else(|| self.access.edit.as_ref().map(|edit| edit.layout()))
            })
    }
    fn run(self: Box<Self>, exclusive: Option<trames_linux::HostFileAdmission>) {
        if self.is_export() {
            self.run_export(exclusive);
            return;
        }
        if self.conditional_edit() {
            self.run_edit(exclusive);
            return;
        }
        if self.unconditional_import() {
            drop(exclusive);
            self.run_import();
            return;
        }
        let Self {
            mut vfs,
            command,
            resources,
            completion,
            ..
        } = *self;
        drop(exclusive);
        let _resources = resources.enter();
        Adapter::execute(&completion.session, &mut vfs, command);
    }
    fn fail(mut self: Box<Self>) {
        drop(self.import.take());
        drop(self.export.take());
        drop(self.edit.take());
        fail_command(self.command, "host filesystem executor closed".into());
    }
}
fn fail_command(command: Command, error: String) {
    match command {
        Command::Transfer(t) => {
            let _ = t.result.send(Err(error));
        }
        Command::Timezone(_, reply)
        | Command::MountHost(_, reply)
        | Command::UnmountHost(_, reply) => {
            let _ = reply.send(Err(error));
        }
        #[cfg(feature = "android")]
        Command::AndroidLogcat(reply) => {
            let _ = reply.send(Err(error));
        }
    }
}

#[cfg(test)]
fn file_inode(vfs: &Vfs, path: &[u8]) -> Result<u64, String> {
    let stat = vfs
        .stat_at_flags(trames_vfs::AT_FDCWD, path, true)
        .map_err(|e| e.to_string())?;
    Ok(u64::from_le_bytes(stat[8..16].try_into().unwrap()))
}
fn verify_saved_edit(
    replacement: &mut File,
    expected: &TransferVersion,
    cancelled: impl Fn() -> bool,
) -> Result<(), String> {
    if [
        expected.sha256.as_str(),
        expected.replacement_sha256.as_str(),
    ]
    .iter()
    .any(|value| value.len() != 64 || !value.bytes().all(|b| b.is_ascii_hexdigit()))
    {
        return Err("invalid edit checksum".into());
    }
    let mut source = Sha256::new();
    let mut buffer = [0; 65536];
    loop {
        if cancelled() {
            return Err("transfer cancelled".into());
        }
        let count = replacement.read(&mut buffer).map_err(|e| e.to_string())?;
        if count == 0 {
            break;
        }
        source.update(&buffer[..count]);
    }
    replacement.rewind().map_err(|e| e.to_string())?;
    if format!("{:x}", source.finalize()) != expected.replacement_sha256 {
        return Err("saved edit checksum mismatch; copy retained".into());
    }
    Ok(())
}
/// Legacy capability-less stopped caller. Production edits use HostEdit
/// original-file admission and a combined compare/replace transaction.
#[cfg(test)]
fn check_edit_version(
    vfs: &Vfs,
    path: &[u8],
    replacement: &mut File,
    expected: &TransferVersion,
) -> Result<bool, String> {
    verify_saved_edit(replacement, expected, || false)?;
    let stat = vfs
        .stat_at_flags(trames_vfs::AT_FDCWD, path, true)
        .map_err(|e| e.to_string())?;
    let root = vfs
        .stat_at(trames_vfs::AT_FDCWD, b"/")
        .map_err(|e| e.to_string())?;
    if stat[..8] != root[..8] {
        return Err("edited path is covered by another filesystem; copy retained".into());
    }
    if u32::from_le_bytes(stat[16..20].try_into().unwrap()) & 0o170000 != 0o100000 {
        return Err("edited Linux path is no longer a regular file; copy retained".into());
    }
    struct HashWriter(Sha256);
    impl Write for HashWriter {
        fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
            self.0.update(bytes);
            Ok(bytes.len())
        }
        fn flush(&mut self) -> io::Result<()> {
            Ok(())
        }
    }
    let mut current = HashWriter(Sha256::new());
    vfs.export_writer(path, &mut current)
        .map_err(|e| e.to_string())?;
    let current = format!("{:x}", current.0.finalize());
    if current == expected.replacement_sha256 {
        return Ok(true);
    }
    if u64::from_le_bytes(stat[8..16].try_into().unwrap()) != expected.inode
        || current != expected.sha256
    {
        return Err("Linux file changed since it was opened; edited copy retained".into());
    }
    Ok(false)
}
impl GuestOutput for Adapter {
    fn host_memory_source(
        &self,
    ) -> Option<Arc<dyn Fn() -> trames_linux::HostMemoryInfo + Send + Sync>> {
        crate::host_memory::source()
    }
    fn host_spawn(&mut self) -> Option<trames_linux::HostSpawn> {
        #[cfg(feature = "android")]
        {
            self.session.diagnostic_launch.lock().ok()?.take()
        }
        #[cfg(not(feature = "android"))]
        {
            None
        }
    }
    fn bind_host_files(
        &mut self,
        _: Arc<dyn trames_linux::FileExecutor>,
        layouts: Arc<trames_linux::FileLayouts>,
    ) {
        self.host_files = Some(layouts);
    }
    fn paused(&self) -> bool {
        self.session.monotonic.paused()
    }
    fn finish_host(&mut self) {
        #[cfg(feature = "android")]
        if let Ok(mut launches) = self.session.diagnostic_launch.lock() {
            launches.close();
        }
        if let Some(command) = self.pending.take() {
            fail_command(
                command,
                "session exited before file command admission".into(),
            );
        }
        let (closed, receiver) = mpsc::sync_channel(0);
        drop(closed);
        let commands = std::mem::replace(&mut self.commands, receiver);
        for command in commands.try_iter().take(8) {
            fail_command(
                command,
                "session exited before file command admission".into(),
            );
        }
        // Dropping the old receiver closes racing sends as well. Already
        // admitted original I/O retains its own completion and output drain.
    }
    fn flush_output(&mut self) -> io::Result<bool> {
        if self.pending.is_none() {
            self.pending = self.commands.try_recv().ok();
        }
        Ok(self.pending.is_none()
            && self
                .host_active
                .as_ref()
                .is_none_or(|done| done.load(Ordering::Acquire)))
    }

    fn source_console(&mut self) -> Arc<dyn trames_vfs::ConsoleIo> {
        let input = self.session.clone();
        let output = self.session.clone();
        let poll = self.session.clone();
        Arc::new(
            trames_vfs::ConsoleCallbacks::new(
                move |count| {
                    if input.multiple_terminals {
                        return Err(trames_vfs::Errno(11));
                    }
                    let mut buffers = input.buffers.lock().unwrap();
                    let bytes = buffers.terminals.get_mut(&1).ok_or(trames_vfs::Errno(5))?;
                    if count == 0 {
                        return Ok(Vec::new());
                    }
                    if bytes.input.is_empty() {
                        return Err(trames_vfs::Errno(11));
                    }
                    let count = count.min(bytes.input.len());
                    let data = bytes.input.drain(..count).collect();
                    input.console_revision[0].fetch_add(1, Ordering::Relaxed);
                    Ok(data)
                },
                move |_, bytes| {
                    let mut buffers = output.buffers.lock().unwrap();
                    let Some(buffer) = buffers.terminals.get_mut(&1) else {
                        return Ok(bytes.len());
                    };
                    let count = bytes.len().min(QUEUE_LIMIT - buffer.output.len());
                    if count == 0 && !bytes.is_empty() {
                        return Err(trames_vfs::Errno(11));
                    }
                    buffer.output.extend(&bytes[..count]);
                    if count != 0 {
                        output.console_revision[1].fetch_add(1, Ordering::Relaxed);
                    }
                    Ok(count)
                },
                move |stream, events| {
                    // Multi-terminal input belongs to each live PTY master.
                    // Closing channel 1 must not turn this disabled transport
                    // into permanent HUP readiness while reads return EAGAIN.
                    if stream == trames_vfs::ConsoleStream::Input && poll.multiple_terminals {
                        return (0, [0; 2]);
                    }
                    let buffers = poll.buffers.lock().unwrap();
                    let Some(buffer) = buffers.terminals.get(&1) else {
                        // Writes to a removed primary channel are discarded,
                        // so they remain writable rather than reporting HUP.
                        let ready = if stream == trames_vfs::ConsoleStream::Input {
                            16
                        } else {
                            events & 4
                        };
                        return (ready, [0; 2]);
                    };
                    let ready = if stream == trames_vfs::ConsoleStream::Input {
                        if !buffer.input.is_empty() {
                            1
                        } else {
                            0
                        }
                    } else if buffer.output.len() < QUEUE_LIMIT {
                        4
                    } else {
                        0
                    };
                    (
                        events & ready,
                        [
                            poll.console_revision[0].load(Ordering::Relaxed),
                            poll.console_revision[1].load(Ordering::Relaxed),
                        ],
                    )
                },
            )
            .readiness(self.session.console_readiness.clone()),
        )
    }
    fn cancellation_requested(&self) -> bool {
        self.session.cancelled.load(Ordering::Acquire)
    }
    fn initialize(&mut self, vfs: &mut Vfs) -> io::Result<()> {
        vfs.monotonic = self.session.monotonic.clone();
        if self.session.multiple_terminals && self.terminals.is_none() {
            self.terminals =
                Some(crate::terminals::NativeTerminals::new(vfs).map_err(io::Error::other)?);
        }
        Ok(())
    }
    fn bind_host_wake(&mut self, wake: Arc<trames_linux::HostWake>) {
        self.session.host_wake.get_or_init(|| wake);
    }
    fn host_interest(&mut self, wait: &mut trames_linux::HostWait) -> io::Result<()> {
        wait.retain([self.session.console_readiness.subscribe(wait.signal())]);
        if let Some(terminals) = &self.terminals {
            wait.retain(terminals.subscribe(wait.signal()));
        }
        if let Some(init) = &self.init_monitor {
            wait.retain([init.subscribe(wait.signal())]);
        }
        Ok(())
    }
    fn poll_host(&mut self, vfs: &Vfs) -> io::Result<trames_linux::HostState> {
        if self.cancellation_requested() {
            return Ok(trames_linux::HostState::Cancelled);
        }
        if let Some(init) = &mut self.init_monitor {
            init.control(false)
                .map_err(|e| io::Error::other(e.to_string()))?;
        }
        self.progress_commands(vfs)?;
        if self.session.multiple_terminals {
            let terminals = self
                .terminals
                .as_mut()
                .ok_or_else(|| io::Error::other("host terminals are not initialized"))?;
            let mut buffers = self
                .session
                .buffers
                .lock()
                .map_err(|_| io::Error::other("session lock failed"))?;
            if terminals.pump(&mut buffers.terminals) {
                self.session.notify_host();
            }
        }
        if self.snapshot_at.elapsed() >= Duration::from_secs(1) {
            self.snapshot(vfs);
            self.snapshot_at = Instant::now();
        }
        Ok(trames_linux::HostState::Running)
    }

    fn write(&mut self, _: OutputFd, bytes: &[u8]) -> io::Result<usize> {
        let mut b = self
            .session
            .buffers
            .lock()
            .map_err(|_| io::Error::other("session lock failed"))?;
        let Some(b) = b.terminals.get_mut(&1) else {
            return Ok(bytes.len());
        };
        let count = bytes.len().min(QUEUE_LIMIT - b.output.len());
        if count == 0 && !bytes.is_empty() {
            return Err(io::ErrorKind::WouldBlock.into());
        }
        b.output.extend(&bytes[..count]);
        Ok(count)
    }
    fn poll_stdin(&mut self, bytes: &mut [u8]) -> io::Result<usize> {
        if self.session.multiple_terminals {
            return Err(io::ErrorKind::WouldBlock.into());
        }
        let mut b = self
            .session
            .buffers
            .lock()
            .map_err(|_| io::Error::other("session lock failed"))?;
        let b = b
            .terminals
            .get_mut(&1)
            .ok_or_else(|| io::Error::other("primary terminal closed"))?;
        if b.input.is_empty() {
            return Err(io::ErrorKind::WouldBlock.into());
        }
        let count = bytes.len().min(b.input.len());
        for byte in &mut bytes[..count] {
            *byte = b.input.pop_front().expect("bounded input");
        }
        Ok(count)
    }
    fn stdin_ready(&mut self) -> io::Result<bool> {
        if self.session.multiple_terminals {
            return Ok(false);
        }
        Ok(self
            .session
            .buffers
            .lock()
            .map_err(|_| io::Error::other("session lock failed"))?
            .terminals
            .get(&1)
            .is_some_and(|b| !b.input.is_empty()))
    }
    fn terminal_event(&mut self) -> Option<TerminalEvent> {
        if self.session.multiple_terminals {
            return None;
        }
        self.session
            .buffers
            .lock()
            .ok()?
            .terminals
            .get_mut(&1)?
            .size
            .take()
            .map(|(rows, columns)| TerminalEvent::Resize { rows, columns })
    }
}

#[cfg(test)]
mod memory_tests {
    use super::*;
    #[test]
    fn android_timezone_preserves_the_system_namespace_and_linux_still_receives_rules() {
        use trames_distro::boot::Target;
        use trames_vfs::AT_FDCWD;
        let mut android = Vfs::default();
        android
            .import_file(b"/system/etc/original", b"keep".to_vec())
            .unwrap();
        android
            .symlink_at(b"/system/etc", AT_FDCWD, b"/etc")
            .unwrap();
        let mut rules = vec![0; 44];
        rules[..4].copy_from_slice(b"TZif");
        let timezone = HostTimezone {
            identifier: "Etc/UTC".into(),
            data: rules,
        };
        // The Linux-only writer fails on this real Android namespace shape.
        assert!(trames_distro::synchronize_timezone(
            &mut android,
            &timezone.identifier,
            &timezone.data
        )
        .unwrap_err()
        .to_string()
        .contains("errno 20"));
        let before = android.capacity().nodes_used;
        apply_host_timezone(&mut android, Target::Android, &timezone).unwrap();
        assert_eq!(android.capacity().nodes_used, before);
        assert_eq!(
            android.readlink_at(AT_FDCWD, b"/etc").unwrap(),
            b"/system/etc"
        );
        assert!(android.stat_at(AT_FDCWD, b"/system/etc/localtime").is_err());
        let mut linux = Vfs::default();
        apply_host_timezone(&mut linux, Target::Linux, &timezone).unwrap();
        let fd = linux.open_at(AT_FDCWD, b"/etc/localtime", 0, 0).unwrap();
        assert_eq!(linux.read(fd, 16384).unwrap(), timezone.data);
        linux.close(fd).unwrap();
    }
    pub(super) fn test_adapter(init_monitor: Option<trames_distro::systemd::Monitor>) -> Adapter {
        let (commands, receiver) = mpsc::sync_channel(8);
        let session = Arc::new(Session {
            display: Default::default(),
            wayland: Mutex::new(None),
            bridge: Default::default(),
            buffers: Mutex::new(Buffers {
                terminals: BTreeMap::from([(1, Default::default())]),
                status: Status {
                    phase: "running",
                    error: None,
                    exit_code: None,
                    budget_bytes: 0,
                    used_bytes: 0,
                    available_bytes: 0,
                    volume_total_bytes: 0,
                    node_limit: 0,
                    nodes_used: 0,
                },
            }),
            console_revision: Default::default(),
            console_readiness: Arc::default(),
            host_wake: Default::default(),
            cancelled: AtomicBool::new(false),
            monotonic: trames_shared::monotonic::Monotonic::session(true, false),
            multiple_terminals: false,
            target: trames_distro::boot::Target::Linux,
            next_terminal: AtomicU64::new(2),
            commands,
            transfers: Mutex::new(BTreeMap::new()),
            next_transfer: AtomicU64::new(1),
            #[cfg(feature = "android")]
            diagnostic_busy: AtomicBool::new(false),
            #[cfg(feature = "android")]
            diagnostic_launch: Mutex::new(Default::default()),
            root_network: Mutex::new(None),
            web_proxy: Mutex::new(None),
        });
        Adapter {
            session: session.clone(),
            commands: receiver,
            snapshot_at: Instant::now(),
            terminals: None,
            pending: None,
            host_files: None,
            host_active: None,
            init_monitor,
        }
    }
    #[test]
    fn closed_source_rejects_unadmitted_commands_and_drains_actual_file_work() {
        let mut adapter = test_adapter(None);
        let (first, pending) = mpsc::sync_channel(1);
        let (second, queued) = mpsc::sync_channel(1);
        let timezone = || HostTimezone {
            identifier: "UTC".into(),
            data: Vec::new(),
        };
        adapter.pending = Some(Command::Timezone(timezone(), first));
        assert!(adapter
            .session
            .commands
            .try_send(Command::Timezone(timezone(), second))
            .is_ok());
        let done = Arc::new(AtomicBool::new(false));
        adapter.host_active = Some(done.clone());
        adapter.finish_host();
        assert!(pending
            .recv()
            .unwrap()
            .unwrap_err()
            .contains("session exited"));
        assert!(queued
            .recv()
            .unwrap()
            .unwrap_err()
            .contains("session exited"));
        assert!(!adapter.flush_output().unwrap());
        done.store(true, Ordering::Release);
        assert!(adapter.flush_output().unwrap());
    }
    type HostJob = (
        Box<dyn trames_linux::HostFileTask>,
        Option<trames_linux::HostFileAdmission>,
    );
    struct TestDisk(mpsc::Sender<HostJob>);
    impl trames_linux::FileExecutor for TestDisk {
        fn submit_file(&self, _: trames_vfs::FileWork, _: Arc<trames_linux::FileResult>) {
            panic!("host fixture submits no guest disk work")
        }
        fn submit_host(
            &self,
            job: Box<dyn trames_linux::HostFileTask>,
            admission: Option<trames_linux::HostFileAdmission>,
        ) {
            self.0.send((job, admission)).unwrap();
        }
    }
    pub(super) fn disk(adapter: &mut Adapter) -> mpsc::Receiver<HostJob> {
        let (send, receive) = mpsc::channel();
        let executor = Arc::new(TestDisk(send));
        adapter.bind_host_files(executor.clone(), trames_linux::FileLayouts::new(executor));
        receive
    }
    pub(super) fn run_host(adapter: &Adapter, disk: &mpsc::Receiver<HostJob>) {
        let layouts = adapter.host_files.as_ref().unwrap();
        for request in layouts.take_owner() {
            assert!(layouts.try_submit(request).is_ok());
        }
        let (job, admission) = disk.recv_timeout(Duration::from_secs(3)).unwrap();
        job.run(admission);
    }
    #[test]
    fn paused_live_control_keeps_cancellation_distinct() {
        let vfs = Vfs::default();
        let mut adapter = test_adapter(None);
        adapter.session.monotonic.set_paused(true);
        assert!(adapter.paused());
        assert_eq!(
            adapter.poll_host(&vfs).unwrap(),
            trames_linux::HostState::Running
        );
        adapter.session.cancelled.store(true, Ordering::Relaxed);
        assert_eq!(
            adapter.poll_host(&vfs).unwrap(),
            trames_linux::HostState::Cancelled
        );
        assert_eq!(
            adapter.poll_host(&vfs).unwrap(),
            trames_linux::HostState::Cancelled
        );
    }
    #[test]
    fn closed_primary_channel_does_not_wake_the_independent_terminal_transport() {
        use trames_vfs::ConsoleStream;
        let mut adapter = test_adapter(None);
        Arc::get_mut(&mut adapter.session)
            .unwrap()
            .multiple_terminals = true;
        adapter.session.buffers.lock().unwrap().terminals.remove(&1);
        let console = adapter.source_console();
        for _ in 0..4 {
            // Multi-terminal input is delivered by the actual PTY master, not
            // this legacy primary channel. WouldBlock cannot advertise HUP.
            assert_eq!(console.poll(ConsoleStream::Input, 1).0, 0);
            assert_eq!(console.read(1), Err(trames_vfs::Errno(11)));
            assert_eq!(console.poll(ConsoleStream::Output, 4).0, 4);
            assert_eq!(
                console.write(ConsoleStream::Output, b"closed channel"),
                Ok(14)
            );
        }
    }
    #[test]
    fn multiple_terminals_are_initialized_before_live_polling() {
        let mut vfs = Vfs::default();
        let mut adapter = test_adapter(None);
        Arc::get_mut(&mut adapter.session)
            .unwrap()
            .multiple_terminals = true;
        assert!(adapter.poll_host(&vfs).is_err());
        adapter.initialize(&mut vfs).unwrap();
        assert!(adapter.terminals.is_some());
        for _ in 0..3 {
            assert_eq!(
                adapter.poll_host(&vfs).unwrap(),
                trames_linux::HostState::Running
            );
        }
    }
    #[test]
    fn filesystem_commands_keep_source_execution_and_paused_completion() {
        let vfs = Vfs::default();
        let mut adapter = test_adapter(None);
        let disk = disk(&mut adapter);
        let path = std::env::temp_dir().join(format!("trames-host-command-{}", std::process::id()));
        fs::write(&path, b"original").unwrap();
        let (reply, result) = mpsc::sync_channel(1);
        adapter
            .session
            .commands
            .send(Command::Transfer(Transfer {
                options: TransferOptions {
                    guest: "/file".into(),
                    host: path.clone(),
                    export: false,
                    token: 0,
                    maximum_bytes: None,
                    replace: false,
                    expected: None,
                },
                result: reply,
                cancelled: Arc::new(AtomicBool::new(false)),
            }))
            .unwrap();
        assert_eq!(
            adapter.poll_host(&vfs).unwrap(),
            trames_linux::HostState::Running
        );
        assert!(!adapter.flush_output().unwrap());
        run_host(&adapter, &disk);
        let inode = result.recv().unwrap().unwrap();
        fs::write(&path, b"edited").unwrap();
        let (reply, result) = mpsc::sync_channel(1);
        adapter
            .session
            .commands
            .send(Command::Transfer(Transfer {
                options: TransferOptions {
                    guest: "/file".into(),
                    host: path.clone(),
                    export: false,
                    token: 0,
                    maximum_bytes: None,
                    replace: true,
                    expected: Some(TransferVersion {
                        inode,
                        sha256: format!("{:x}", Sha256::digest(b"original")),
                        replacement_sha256: format!("{:x}", Sha256::digest(b"edited")),
                    }),
                },
                result: reply,
                cancelled: Arc::new(AtomicBool::new(false)),
            }))
            .unwrap();
        adapter.session.monotonic.set_paused(true);
        assert_eq!(
            adapter.poll_host(&vfs).unwrap(),
            trames_linux::HostState::Running
        );
        assert!(adapter.paused());
        run_host(&adapter, &disk);
        assert_ne!(result.recv().unwrap().unwrap(), inode);
        let mut bytes = Vec::new();
        vfs.export_writer(b"/file", &mut bytes).unwrap();
        assert_eq!(bytes, b"edited");
        adapter.session.monotonic.set_paused(false);
        let (reply, result) = mpsc::sync_channel(1);
        adapter
            .session
            .commands
            .send(Command::Timezone(
                HostTimezone {
                    identifier: "UTC".into(),
                    data: {
                        let mut tz = vec![0; 44];
                        tz[..4].copy_from_slice(b"TZif");
                        tz
                    },
                },
                reply,
            ))
            .unwrap();
        assert_eq!(
            adapter.poll_host(&vfs).unwrap(),
            trames_linux::HostState::Running
        );
        run_host(&adapter, &disk);
        result.recv().unwrap().unwrap();
        let output = path.with_extension("export");
        let _ = fs::remove_file(&output);
        let (reply, result) = mpsc::sync_channel(1);
        adapter
            .session
            .commands
            .send(Command::Transfer(Transfer {
                options: TransferOptions {
                    guest: "/file".into(),
                    host: output.clone(),
                    export: true,
                    token: 0,
                    maximum_bytes: None,
                    replace: false,
                    expected: None,
                },
                result: reply,
                cancelled: Arc::new(AtomicBool::new(false)),
            }))
            .unwrap();
        assert_eq!(
            adapter.poll_host(&vfs).unwrap(),
            trames_linux::HostState::Running
        );
        run_host(&adapter, &disk);
        result.recv().unwrap().unwrap();
        assert_eq!(fs::read(&output).unwrap(), b"edited");
        assert!(adapter.flush_output().unwrap());
        fs::remove_file(path).unwrap();
        fs::remove_file(output).unwrap();
    }
    #[test]
    fn init_notifications_progress_without_requesting_a_stopped_callback() {
        let mut vfs = Vfs::default();
        vfs.import_reader(
            b"/usr/lib/systemd/systemd",
            &mut b"init endpoint fixture".as_slice(),
            true,
        )
        .unwrap();
        for path in [b"/run".as_slice(), b"/sys", b"/dev"] {
            if vfs.stat_at(trames_vfs::AT_FDCWD, path).is_err() {
                vfs.mkdir_at(trames_vfs::AT_FDCWD, path, 0o755).unwrap();
            }
        }
        let monitor = trames_distro::systemd::prepare(&mut vfs).unwrap();
        let mut adapter = test_adapter(Some(monitor));
        let session = adapter.session.clone();
        let sender = vfs.local_create(2, 0).unwrap();
        let sender = vfs.local_socket(sender).unwrap().unwrap();
        for round in 0..2 {
            vfs.local_send_credentials(
                &sender,
                b"READY=1\nX_SYSTEMD_SIGNALS_LEVEL=2",
                0,
                Some(b"\x01\x00/run/host/notify\x00"),
                Default::default(),
                [1, 0, 0],
            )
            .unwrap();
            assert_eq!(
                adapter.poll_host(&vfs).unwrap(),
                trames_linux::HostState::Running
            );
            assert_eq!(
                adapter
                    .init_monitor
                    .as_mut()
                    .unwrap()
                    .control(true)
                    .unwrap(),
                if round == 0 { Some(37) } else { None }
            );
        }
        session.monotonic.set_paused(true);
        assert_eq!(
            adapter.poll_host(&vfs).unwrap(),
            trames_linux::HostState::Running
        );
        assert!(adapter.paused());
    }

    #[test]
    fn runtime_tmpfs_is_fresh_after_cold_disk_reopen() {
        let path = std::env::temp_dir().join(format!(
            "trames-runtime-mounts-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        {
            let mut vfs = Vfs::open_disk(&path, DiskOptions::default()).unwrap();
            trames_distro::boot::prepare_runtime_mounts(&mut vfs).unwrap();
            for file in [b"/run/stale.pid".as_slice(), b"/dev/shm/stale".as_slice()] {
                let fd = vfs
                    .open_at(trames_vfs::AT_FDCWD, file, 0x41, 0o600)
                    .unwrap();
                vfs.write(fd, b"old session").unwrap();
                vfs.close(fd).unwrap();
            }
            vfs.sync().unwrap();
        }
        {
            let mut vfs = Vfs::open_disk(&path, DiskOptions::default()).unwrap();
            trames_distro::boot::prepare_runtime_mounts(&mut vfs).unwrap();
            assert!(vfs
                .stat_at(trames_vfs::AT_FDCWD, b"/run/stale.pid")
                .is_err());
            assert!(vfs
                .stat_at(trames_vfs::AT_FDCWD, b"/dev/shm/stale")
                .is_err());
            assert_eq!(
                &vfs.statfs_at(b"/dev/shm").unwrap()[..8],
                &0x01021994u64.to_le_bytes()
            );
        }
        std::fs::remove_dir_all(path).unwrap();
    }
    #[test]
    fn runtime_tmpfs_precedes_wayland_and_repeated_preparation_preserves_live_files() {
        let mut vfs = Vfs::default();
        trames_distro::boot::prepare_runtime_mounts(&mut vfs).unwrap();
        for (path, mode) in [
            (b"/run".as_slice(), 0o755),
            (b"/dev/shm".as_slice(), 0o1777),
        ] {
            assert_eq!(
                &vfs.statfs_at(path).unwrap()[..8],
                &0x01021994u64.to_le_bytes()
            );
            assert_eq!(
                u32::from_le_bytes(
                    vfs.stat_at(trames_vfs::AT_FDCWD, path).unwrap()[16..20]
                        .try_into()
                        .unwrap()
                ) & 0o7777,
                mode
            );
        }
        let shm = vfs.statfs_at(b"/dev/shm").unwrap();
        let block = u64::from_le_bytes(shm[8..16].try_into().unwrap());
        let blocks = u64::from_le_bytes(shm[16..24].try_into().unwrap());
        assert_eq!(block * blocks, 64 << 20);
        assert_eq!(
            &shm[16..24],
            &shm[24..32],
            "empty shm is lazy, not preallocated"
        );
        let run = vfs
            .mount_id_at(trames_vfs::AT_FDCWD, b"/run", false)
            .unwrap();
        let shm = vfs
            .mount_id_at(trames_vfs::AT_FDCWD, b"/dev/shm", false)
            .unwrap();
        let _wayland = vfs.enable_wayland(b"/run/user/0").unwrap();
        let socket = vfs
            .stat_at(trames_vfs::AT_FDCWD, b"/run/user/0/wayland-0")
            .unwrap();
        let fd = vfs
            .open_at(trames_vfs::AT_FDCWD, b"/run/live.pid", 0x41, 0o600)
            .unwrap();
        vfs.write(fd, b"123\n").unwrap();
        vfs.close(fd).unwrap();
        trames_distro::boot::prepare_runtime_mounts(&mut vfs).unwrap();
        assert_eq!(
            vfs.mount_id_at(trames_vfs::AT_FDCWD, b"/run", false)
                .unwrap(),
            run
        );
        assert_eq!(
            vfs.mount_id_at(trames_vfs::AT_FDCWD, b"/dev/shm", false)
                .unwrap(),
            shm
        );
        assert_eq!(
            vfs.stat_at(trames_vfs::AT_FDCWD, b"/run/user/0/wayland-0")
                .unwrap()[8..16],
            socket[8..16]
        );
        assert_eq!(
            u64::from_le_bytes(
                vfs.stat_at(trames_vfs::AT_FDCWD, b"/run/live.pid").unwrap()[48..56]
                    .try_into()
                    .unwrap()
            ),
            4
        );
        let peer = vfs.clone();
        assert_eq!(
            peer.mount_id_at(trames_vfs::AT_FDCWD, b"/run", false)
                .unwrap(),
            run
        );
    }
    #[test]
    fn managed_dns_is_routable_for_containers_and_preserves_custom_configs() {
        let mut vfs = Vfs::default();
        for dir in [b"/etc".as_slice(), b"/root".as_slice()] {
            if vfs.stat_at(trames_vfs::AT_FDCWD, dir).is_err() {
                vfs.mkdir_at(trames_vfs::AT_FDCWD, dir, 0o755).unwrap();
            }
        }
        let read = |vfs: &mut Vfs| {
            let fd = vfs
                .open_at(trames_vfs::AT_FDCWD, b"/etc/resolv.conf", 0, 0)
                .unwrap();
            let bytes = vfs.read(fd, 1024).unwrap();
            vfs.close(fd).unwrap();
            bytes
        };
        prepare_guest_defaults(&mut vfs, "full", "alpine").unwrap();
        assert_eq!(read(&mut vfs), b"nameserver 169.254.0.53\n");
        prepare_guest_defaults(&mut vfs, "loopback", "alpine").unwrap();
        assert_eq!(read(&mut vfs), b"nameserver 127.0.0.53\n");
        prepare_guest_defaults(&mut vfs, "full", "alpine").unwrap();
        assert_eq!(read(&mut vfs), b"nameserver 169.254.0.53\n");
        let fd = vfs
            .open_at(trames_vfs::AT_FDCWD, b"/etc/resolv.conf", 1 | 0x200, 0)
            .unwrap();
        vfs.write(fd, b"nameserver 1.1.1.1\n# user override\n")
            .unwrap();
        vfs.close(fd).unwrap();
        prepare_guest_defaults(&mut vfs, "full", "debian").unwrap();
        assert_eq!(read(&mut vfs), b"nameserver 1.1.1.1\n# user override\n");
        let shipped=b"# https://1.1.1.1 (privacy-focused, highly-available DNS service)\nnameserver 1.1.1.1\nnameserver 1.0.0.1\n";
        let fd = vfs
            .open_at(trames_vfs::AT_FDCWD, b"/etc/resolv.conf", 1 | 0x200, 0)
            .unwrap();
        vfs.write(fd, shipped).unwrap();
        vfs.close(fd).unwrap();
        prepare_guest_defaults(&mut vfs, "full", "custom").unwrap();
        assert_eq!(read(&mut vfs), shipped);
        prepare_guest_defaults(&mut vfs, "full", "debian").unwrap();
        assert_eq!(read(&mut vfs), b"nameserver 169.254.0.53\n");
    }
    #[test]
    fn optional_json_budgets_preserve_defaults_and_validate_before_start() {
        let base = serde_json::json!({"store":"/tmp/trames-memory-options", "volume_total": 1 << 30, "volume_available": 1 << 30});
        let options: Options = serde_json::from_value(base.clone()).unwrap();
        assert_eq!(
            memory_limits(&options).unwrap(),
            trames_core::MemoryLimits::default()
        );
        assert!(memory_limits(&options).unwrap().is_host_managed());
        let mut process_only = base.clone();
        process_only["process_memory_budget_bytes"] = serde_json::json!(2usize << 30);
        let options = serde_json::from_value(process_only).unwrap();
        let limits = memory_limits(&options).unwrap();
        assert!(limits.is_host_managed());
        assert_eq!(limits.per_process, 2 << 30);
        let mut custom = base;
        custom["memory_budget_bytes"] = serde_json::json!(4usize << 30);
        let options = serde_json::from_value(custom.clone()).unwrap();
        assert_eq!(memory_limits(&options).unwrap().per_process, 4 << 30);
        custom["process_memory_budget_bytes"] = serde_json::json!(2usize << 30);
        let options: Options = serde_json::from_value(custom.clone()).unwrap();
        assert_eq!(memory_limits(&options).unwrap().per_process, 2 << 30);
        custom["process_memory_budget_bytes"] = serde_json::json!(8usize << 30);
        let options: Options = serde_json::from_value(custom).unwrap();
        assert!(Session::start(options).is_err());
    }
    #[test]
    fn fileprovider_commit_detects_same_inode_edits_and_retries_completed_saves() {
        use std::io::Cursor;
        let mut vfs = Vfs::default();
        vfs.import_reader(b"/edit.txt", &mut Cursor::new(b"old"), false)
            .unwrap();
        let stat = vfs.stat_at(trames_vfs::AT_FDCWD, b"/edit.txt").unwrap();
        let path = std::env::temp_dir().join(format!(
            "trames-edit-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::write(&path, b"new").unwrap();
        let mut file = File::open(&path).unwrap();
        let expected = TransferVersion {
            inode: u64::from_le_bytes(stat[8..16].try_into().unwrap()),
            sha256: format!("{:x}", Sha256::digest(b"old")),
            replacement_sha256: format!("{:x}", Sha256::digest(b"new")),
        };
        assert!(!check_edit_version(&vfs, b"/edit.txt", &mut file, &expected).unwrap());
        let fd = vfs
            .open_at(trames_vfs::AT_FDCWD, b"/edit.txt", 1 | 0x200, 0)
            .unwrap();
        vfs.write(fd, b"bad").unwrap();
        vfs.close(fd).unwrap();
        assert!(check_edit_version(&vfs, b"/edit.txt", &mut file, &expected)
            .unwrap_err()
            .contains("changed"));
        vfs.import_reader_replace(b"/edit.txt", &mut Cursor::new(b"new"))
            .unwrap();
        assert!(check_edit_version(&vfs, b"/edit.txt", &mut file, &expected).unwrap());
        fs::write(&path, b"tampered").unwrap();
        assert!(check_edit_version(&vfs, b"/edit.txt", &mut file, &expected)
            .unwrap_err()
            .contains("checksum"));
        fs::remove_file(path).unwrap();
    }
    #[cfg(unix)]
    #[test]
    fn host_mounts_create_mountpoints_and_enforce_readonly_and_readwrite() {
        let base = std::env::temp_dir().join(format!(
            "trames-host-mount-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let rw_dir = base.join("rw");
        let ro_dir = base.join("ro");
        fs::create_dir_all(&rw_dir).unwrap();
        fs::create_dir_all(&ro_dir).unwrap();
        fs::write(rw_dir.join("hello.txt"), b"from-host").unwrap();
        fs::write(ro_dir.join("locked.txt"), b"readonly").unwrap();

        let mut vfs = Vfs::default();
        assert!(apply_host_mounts(
            &mut vfs,
            &[HostMount {
                target: "mnt/iPad/Shared".into(),
                host: rw_dir.clone(),
                readonly: false,
            }]
        )
        .is_err());
        assert!(apply_host_mounts(
            &mut vfs,
            &[HostMount {
                target: "/mnt/iPad/../escape".into(),
                host: rw_dir.clone(),
                readonly: false,
            }]
        )
        .is_err());

        apply_host_mounts(
            &mut vfs,
            &[
                HostMount {
                    target: "/mnt/iPad/Shared".into(),
                    host: rw_dir.clone(),
                    readonly: false,
                },
                HostMount {
                    target: "/mnt/iPad/ReadOnly".into(),
                    host: ro_dir.clone(),
                    readonly: true,
                },
            ],
        )
        .unwrap();

        let fd = vfs
            .open_at(trames_vfs::AT_FDCWD, b"/mnt/iPad/Shared/hello.txt", 0, 0)
            .unwrap();
        let data = vfs.read(fd, 32).unwrap();
        vfs.close(fd).unwrap();
        assert_eq!(data, b"from-host");

        // Write from guest into read-write mount and verify on host.
        let wfd = vfs
            .open_at(
                trames_vfs::AT_FDCWD,
                b"/mnt/iPad/Shared/from-guest.txt",
                1 | 0x40 | 0x200,
                0o644,
            )
            .unwrap();
        vfs.write(wfd, b"guest-data").unwrap();
        vfs.close(wfd).unwrap();
        assert_eq!(
            fs::read(rw_dir.join("from-guest.txt")).unwrap(),
            b"guest-data"
        );

        // Read-only mount rejects writes (EROFS = 30).
        let ro_write = vfs.open_at(
            trames_vfs::AT_FDCWD,
            b"/mnt/iPad/ReadOnly/nope.txt",
            1 | 0x40,
            0o644,
        );
        assert!(ro_write.is_err());

        // Live unmount removes the empty mountpoint directory and remount recreates it as read-write.
        remove_host_mount(&mut vfs, "/mnt/iPad/ReadOnly").unwrap();
        assert!(vfs
            .stat_at(trames_vfs::AT_FDCWD, b"/mnt/iPad/ReadOnly")
            .is_err());
        // Second unmount is an idempotent no-op.
        remove_host_mount(&mut vfs, "/mnt/iPad/ReadOnly").unwrap();
        apply_host_mounts(
            &mut vfs,
            &[HostMount {
                target: "/mnt/iPad/ReadOnly".into(),
                host: ro_dir.clone(),
                readonly: false,
            }],
        )
        .unwrap();
        let rw_fd = vfs
            .open_at(
                trames_vfs::AT_FDCWD,
                b"/mnt/iPad/ReadOnly/now-writable.txt",
                1 | 0x40 | 0x200,
                0o644,
            )
            .unwrap();
        vfs.write(rw_fd, b"ok").unwrap();
        vfs.close(rw_fd).unwrap();
        assert_eq!(fs::read(ro_dir.join("now-writable.txt")).unwrap(), b"ok");

        fs::remove_dir_all(base).unwrap();
    }
}
