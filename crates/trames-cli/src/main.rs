// SPDX-License-Identifier: GPL-3.0-or-later
// Resolve Send through suspended calls and their shared network resources.
#![recursion_limit = "1024"]
use std::{
    env,
    fs::File,
    io::{self, Read, Seek, Write},
    process::ExitCode,
};
use trames_core::{Runtime, DEFAULT_INSTRUCTION_LIMIT};
use trames_linux::{GuestOutput, OutputFd};
use trames_vfs::{DiskOptions, NetworkMode, StorageLimits, Vfs, VolumeSpace};

use trames_cli_common::{storage::storage_budget, terminal::RawTerminal};
fn volume_space(path: &str) -> io::Result<VolumeSpace> {
    let (total_bytes, available_bytes) = trames_cli_common::storage::volume_space(path)?;
    Ok(VolumeSpace {
        total_bytes,
        available_bytes,
    })
}

/// Direct launch keeps an open host file, so a sparse ELF costs only its
/// headers and mapped data. A replacement pathname cannot redirect reads.
struct HostImage(File);
impl trames_elf::Source for HostImage {
    fn read(&mut self, range: std::ops::Range<usize>) -> Result<Vec<u8>, trames_elf::ElfError> {
        let mut bytes = vec![0; range.len()];
        self.0
            .seek(io::SeekFrom::Start(range.start as u64))
            .and_then(|_| self.0.read_exact(&mut bytes))
            .map_err(|_| trames_elf::ElfError::Interpreter(5))?;
        Ok(bytes)
    }
}

struct HostOutput {
    source: std::sync::Arc<trames_vfs::NativeConsole>,
}
impl HostOutput {
    fn new() -> Self {
        Self {
            source: std::sync::Arc::new(trames_vfs::NativeConsole::stdio()),
        }
    }
}
impl GuestOutput for HostOutput {
    fn source_console(&mut self) -> std::sync::Arc<dyn trames_vfs::ConsoleIo> {
        self.source.clone()
    }
    fn poll_host(&mut self, _: &trames_vfs::Vfs) -> io::Result<trames_linux::HostState> {
        Ok(trames_linux::HostState::Running)
    }
    fn stdin_ready(&mut self) -> io::Result<bool> {
        Ok(trames_vfs::ConsoleIo::poll(&*self.source, trames_vfs::ConsoleStream::Input, 1).0 != 0)
    }
    fn poll_stdin(&mut self, bytes: &mut [u8]) -> io::Result<usize> {
        let input =
            trames_vfs::ConsoleIo::read(&*self.source, bytes.len()).map_err(console_error)?;
        bytes[..input.len()].copy_from_slice(&input);
        Ok(input.len())
    }
    fn write(&mut self, fd: OutputFd, bytes: &[u8]) -> io::Result<usize> {
        trames_vfs::ConsoleIo::write(
            &*self.source,
            match fd {
                OutputFd::Stdout => trames_vfs::ConsoleStream::Output,
                OutputFd::Stderr => trames_vfs::ConsoleStream::Error,
            },
            bytes,
        )
        .map_err(console_error)
    }
}
fn console_error(error: trames_vfs::Errno) -> io::Error {
    match error.0 {
        11 => io::ErrorKind::WouldBlock.into(),
        4 => io::ErrorKind::Interrupted.into(),
        32 => io::ErrorKind::BrokenPipe.into(),
        _ => io::Error::from_raw_os_error(error.0 as i32),
    }
}

fn run() -> Result<u8, Box<dyn std::error::Error>> {
    let mut args = env::args_os()
        .skip(1)
        .map(|arg| arg.into_string().map_err(|_| "arguments must be UTF-8"))
        .collect::<Result<Vec<_>, _>>()?
        .into_iter()
        .peekable();
    let mut budget = DEFAULT_INSTRUCTION_LIMIT;
    let mut trace = false;
    let mut android_init = false;
    let backend = "cached";
    let mut metrics = false;
    let mut cpu_count = None;
    let mut pure_accelerator = false;
    let mut native_bsearch = false;
    let mut native_allocator = false;
    let mut vulkan_accelerator = false;
    let mut video_accelerator = false;
    let mut wayland = false;
    let mut pty = false;
    let mut install_busybox = false;
    let mut files = Vec::new();
    let mut exports = Vec::new();
    let mut storage = None;
    let mut memory_only = false;
    let (mut process_budget, mut total_budget) = (None, None);
    let mut disk_budget = None;
    let mut storage_info = false;
    let mut network = NetworkMode::Full;
    let mut virtual_network = None;
    let mut host_mappings = Vec::new();
    let mut rootfs = None;
    let mut musl_libc = None;
    let mut bionic_bundle = None;
    let mut glibc_bundle = None;
    let mut guest_path = false;
    let mut login_user = "root".to_owned();
    let mut login_cwd = String::new();
    let mut extra_env = Vec::new();
    let mut kernel = trames_distro::environment::Kernel::default();
    if args.peek().is_some_and(|a| a == "--help" || a == "-h") {
        println!("Usage: trames-run [--rootfs VERIFIED_ALPINE_TAR_GZ] [--guest] [--user USER] [--cwd DIR] [--env KEY=VALUE] [--sysctl NAME=VALUE] [--virtual-network ID] [--host-map VIRTUAL_IP=HOST_IP] [--network off|loopback|outbound|full] [--storage DIR | --memory] [--storage-budget BYTES|16GiB|auto] [--storage-info] [--memory-budget SIZE] [--process-memory-budget SIZE] [--max-instructions N] [--trace-syscalls] [--metrics] [--cpus auto|1..32] [--accelerator pure|off] [--native-bsearch] [--native-allocator] [--wayland] [--vulkan] [--video] [--musl-libc HOST_ELF] [--bionic-bundle DIR] [--glibc-bundle DIR] [--file /GUEST=HOST] [--exec-file /GUEST=HOST] [--export /GUEST=HOST] [--install-busybox] [--target linux|android] [--android-init] [--pty] [--] [ELF [ARG ...]]\nDefault native network: full host TCP/UDP access and listeners, subject to host OS permissions; use --network outbound or loopback to restrict it.\n--virtual-network ID selects isolated 10.0.0.ID / fd00::ID and private loopback; ID must be 2..254.\n--host-map explicitly forwards a logical external IP to a trusted host service.\nDefault storage: .trames/storage in the current directory, no implicit quota beyond the backing volume and file format limits.\nThe host manages memory by default. Use --process-memory-budget or --memory-budget to set a per-process or aggregate quota without preallocation.\nImports copy selected host files; exports create new host files after guest exit.\n--memory selects ephemeral RAM-backed storage. auto uses the storage volume's total capacity.");
        return Ok(0);
    }
    while let Some(option) = args.peek() {
        match option.as_str() {
            "--user" | "-u" => {
                args.next();
                login_user = args.next().ok_or("missing user name")?;
                if login_user.is_empty()
                    || login_user
                        .chars()
                        .any(|c| matches!(c, ':' | '/' | '\0' | '\n' | '\r') || c.is_whitespace())
                {
                    return Err("invalid user name".into());
                }
            }
            "--cwd" => {
                args.next();
                login_cwd = args.next().ok_or("missing working directory")?;
                if !login_cwd.starts_with('/') || login_cwd.contains('\0') {
                    return Err("--cwd must be an absolute path".into());
                }
            }
            "--sysctl" => {
                args.next();
                kernel.argument(&args.next().ok_or("missing sysctl declaration")?)?;
            }
            "--cpus" => {
                args.next();
                let value = args.next().ok_or("missing CPU count")?;
                cpu_count = if value == "auto" {
                    None
                } else {
                    let n = value.parse::<usize>()?;
                    if !(1..=32).contains(&n) {
                        return Err("CPU count must be 1..32".into());
                    }
                    Some(n)
                };
            }
            "--rootfs" => {
                args.next();
                rootfs = Some(args.next().ok_or("missing rootfs archive")?);
            }
            "--guest" => {
                args.next();
                guest_path = true;
            }
            "--musl-libc" => {
                args.next();
                musl_libc = Some(args.next().ok_or("missing musl ELF")?);
            }
            "--glibc-bundle" => {
                args.next();
                glibc_bundle = Some(args.next().ok_or("missing glibc bundle directory")?);
            }
            "--bionic-bundle" => {
                args.next();
                bionic_bundle = Some(args.next().ok_or("missing Bionic bundle directory")?);
            }
            "--accelerator" => {
                args.next();
                pure_accelerator = match args.next().as_deref() {
                    Some("pure") => true,
                    Some("off") => false,
                    _ => return Err("--accelerator supports pure or off".into()),
                };
            }
            "--native-bsearch" => {
                args.next();
                native_bsearch = true;
            }
            "--native-allocator" => {
                args.next();
                native_allocator = true;
            }
            "--wayland" => {
                args.next();
                wayland = true;
            }
            "--video" => {
                args.next();
                video_accelerator = true;
            }
            "--vulkan" => {
                args.next();
                vulkan_accelerator = true;
            }
            "--metrics" => {
                args.next();
                metrics = true;
            }
            "--env" => {
                args.next();
                let value = args.next().ok_or("missing environment assignment")?;
                let (name, _) = value
                    .split_once('=')
                    .ok_or("environment requires KEY=VALUE")?;
                if name.is_empty() || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
                {
                    return Err("invalid environment name".into());
                }
                extra_env.push(value);
            }
            "--virtual-network" => {
                args.next();
                virtual_network = Some(
                    args.next()
                        .ok_or("missing virtual environment ID")?
                        .parse::<u8>()?,
                );
            }
            "--host-map" => {
                args.next();
                let value = args.next().ok_or("missing host mapping")?;
                let (virtual_ip, host_ip) = value
                    .split_once('=')
                    .ok_or("host mapping requires VIRTUAL_IP=HOST_IP")?;
                host_mappings.push((
                    virtual_ip.parse::<std::net::IpAddr>()?,
                    host_ip.parse::<std::net::IpAddr>()?,
                ));
            }
            "--network" => {
                args.next();
                network = match args.next().ok_or("missing network mode")?.as_str() {
                    "off" => NetworkMode::Off,
                    "loopback" => NetworkMode::Loopback,
                    "outbound" => NetworkMode::Outbound,
                    "full" => NetworkMode::Full,
                    _ => return Err("network mode must be off, loopback, outbound or full".into()),
                };
            }
            "--memory" => {
                args.next();
                memory_only = true;
            }
            "--storage" => {
                args.next();
                storage = Some(args.next().ok_or("missing storage directory")?);
            }
            "--storage-budget" => {
                args.next();
                disk_budget = Some(args.next().ok_or("missing storage budget")?);
            }
            "--memory-budget" | "--process-memory-budget" => {
                let process = args.next().expect("peeked option") == "--process-memory-budget";
                let value = args.next().ok_or("missing memory budget")?;
                let bytes = usize::try_from(
                    storage_budget(&value).map_err(|e| format!("invalid memory budget: {e}"))?,
                )?;
                if process {
                    process_budget = Some(bytes);
                } else {
                    total_budget = Some(bytes);
                }
            }
            "--storage-info" => {
                args.next();
                storage_info = true;
            }
            "--pty" => {
                args.next();
                pty = true;
            }
            "--install-busybox" => {
                args.next();
                install_busybox = true;
            }
            "--max-instructions" => {
                args.next();
                budget = args.next().ok_or("missing instruction limit")?.parse()?;
                if budget == 0 {
                    return Err("instruction limit must be positive".into());
                }
            }
            "--target" => {
                args.next();
                android_init =
                    trames_distro::boot::Target::parse(&args.next().ok_or("missing target")?)?
                        == trames_distro::boot::Target::Android;
                if android_init {
                    guest_path = true;
                    wayland = true;
                    vulkan_accelerator = true;
                }
            }
            "--android-init" => {
                args.next();
                android_init = true;
            }
            "--trace-syscalls" => {
                args.next();
                trace = true;
            }
            "--file" | "--exec-file" | "--export" => {
                let executable = option == "--exec-file";
                let export = option == "--export";
                args.next();
                let mapping = args.next().ok_or("missing /GUEST=HOST mapping")?;
                let (guest, host) = mapping
                    .split_once('=')
                    .ok_or("file mapping requires /GUEST=HOST")?;
                if export {
                    exports.push((guest.to_string(), host.to_string()));
                } else {
                    files.push((guest.to_string(), host.to_string(), executable));
                }
            }
            _ => break,
        }
    }
    if args.peek().is_some_and(|a| a == "--") {
        args.next();
    }
    let explicit_path = args
        .next()
        .or_else(|| android_init.then(|| "/system/bin/init".to_owned()));
    let mut argv = Vec::new();
    if let Some(p) = &explicit_path {
        argv.push(p.clone());
        argv.extend(args);
    } else if !guest_path {
        return Err("Usage: trames-run [--max-instructions N] [--] ELF [ARG ...]".into());
    }
    if android_init && argv == ["/system/bin/init"] {
        argv.push("second_stage".into());
    }
    let mut envp = vec![
        "PATH=/usr/sbin:/usr/bin:/sbin:/bin".into(),
        "LANG=C".into(),
        "HOME=/root".into(),
        "USER=root".into(),
        "LOGNAME=root".into(),
    ];
    for value in &extra_env {
        let name = value.split_once('=').expect("validated env").0;
        envp.retain(|e: &String| e.split_once('=').is_none_or(|(key, _)| key != name));
        envp.push(value.clone());
    }
    let memory_limits = trames_core::MemoryLimits::configured(process_budget, total_budget)?;
    let mut vfs = Vfs::default();
    if memory_only && (storage.is_some() || disk_budget.is_some()) {
        return Err("--memory cannot be combined with disk options".into());
    }
    if !memory_only {
        let directory = storage.as_deref().unwrap_or(".trames/storage");
        vfs = Vfs::open_disk(directory, DiskOptions::default())?;
        let volume = volume_space(directory)?;
        if let Some(budget) = disk_budget {
            let file_bytes = if budget == "auto" {
                volume.total_bytes
            } else {
                storage_budget(&budget)?
            };
            vfs.set_storage_limits(StorageLimits {
                file_bytes,
                nodes: vfs.capacity().node_limit,
            })?;
        }
        vfs.set_volume_space(volume)?;
    }
    kernel.apply(&vfs)?;
    if let Some(id) = virtual_network {
        let fabric = trames_net::Fabric::new()?;
        for (virtual_ip, host_ip) in host_mappings {
            fabric.map_host_ip(virtual_ip, host_ip)?;
        }
        vfs.configure_virtual_network(&fabric, id, network)?;
    } else {
        if android_init {
            vfs.configure_managed_uplink(network)?;
        } else {
            vfs.configure_network(network)?;
        }
        for (virtual_ip, host_ip) in host_mappings {
            vfs.map_network_host_ip(virtual_ip, host_ip)?;
        }
    }
    if let Some(archive) = rootfs {
        if android_init {
            trames_distro::rootfs::install(std::path::Path::new(&archive), &mut vfs, None)?;
            trames_distro::android::validate_image(&mut vfs)?;
        } else {
            trames_distro::install_alpine(&mut File::open(archive)?, &mut vfs)?;
        }
    }
    if !android_init {
        trames_distro::boot::prepare_shared_memory(&mut vfs)?;
    }
    for (guest, host, executable) in files {
        vfs.import_session_reader(guest.as_bytes(), &mut File::open(host)?, executable)?;
    }
    trames_distro::install_resolver(
        &mut vfs,
        if virtual_network.is_some() {
            b"nameserver 10.0.0.1\n"
        } else {
            b"nameserver 169.254.0.53\n"
        },
    )?;
    if android_init {
        trames_distro::android::prepare(&mut vfs)?;
        for entry in trames_distro::android::environment() {
            let key = entry.split_once('=').unwrap().0;
            if !envp
                .iter()
                .any(|e: &String| e.starts_with(&format!("{key}=")))
            {
                envp.push(entry);
            }
        }
    }
    if trace {
        vfs.retain_kernel_log_bursts();
    }
    if let Some(libc) = musl_libc {
        trames_distro::install_musl(&mut File::open(libc)?, &mut vfs)?;
    }
    if let Some(bundle) = glibc_bundle {
        trames_distro::glibc::install(std::path::Path::new(&bundle), &mut vfs, pure_accelerator)?;
    }
    if let Some(bundle) = bionic_bundle {
        trames_distro::bionic::install(std::path::Path::new(&bundle), &mut vfs, pure_accelerator)?;
    }
    let path = if guest_path && !android_init {
        if login_user == "root" && vfs.stat_at(-100, b"/root").is_err_and(|e| e.0 == 2) {
            vfs.mkdir_at(-100, b"/root", 0o700)?;
        }
        let session = trames_distro::environment::Session {
            user: login_user.clone(),
            shell: argv.clone(),
            cwd: login_cwd.clone(),
        };
        let resolved = trames_distro::environment::resolve_login(&mut vfs, &session);
        if argv.is_empty() {
            argv = resolved.argv.clone();
        }
        for (key, value) in [
            ("HOME", resolved.home.as_str()),
            ("USER", resolved.user.as_str()),
            ("LOGNAME", resolved.user.as_str()),
            ("SHELL", resolved.shell.as_str()),
        ] {
            if !extra_env
                .iter()
                .any(|e: &String| e.split_once('=').is_some_and(|(k, _)| k == key))
            {
                envp.retain(|e: &String| e.split_once('=').is_none_or(|(k, _)| k != key));
                envp.push(format!("{key}={value}"));
            }
        }
        vfs.chdir(resolved.cwd.as_bytes())?;
        argv[0].clone()
    } else {
        if guest_path {
            if vfs.stat_at(-100, b"/root").is_err_and(|e| e.0 == 2) {
                vfs.mkdir_at(-100, b"/root", 0o700)?;
            }
            vfs.chdir(b"/root")?;
        }
        explicit_path.ok_or("Usage: trames-run [--max-instructions N] [--] ELF [ARG ...]")?
    };
    if wayland {
        let directory = envp
            .iter()
            .find_map(|s: &String| s.strip_prefix("XDG_RUNTIME_DIR="))
            .unwrap_or(if android_init {
                "/run/trames-wayland"
            } else {
                "/run/user/0"
            })
            .to_owned();
        vfs.enable_wayland(directory.as_bytes())?;
        if android_init {
            trames_distro::android::display(&mut vfs, directory.as_bytes())?;
        }
        if !envp.iter().any(|s| s.starts_with("XDG_RUNTIME_DIR=")) {
            envp.push(format!("XDG_RUNTIME_DIR={directory}"));
        }
        if !envp.iter().any(|s| s.starts_with("WAYLAND_DISPLAY=")) {
            envp.push("WAYLAND_DISPLAY=wayland-0".into());
        }
    }
    let options = trames_core::RuntimeOptions {
        memory_limits,
        pure_accelerator,
        native_bsearch,
        native_allocator,
        vulkan_accelerator,
        video_accelerator,
        ..Default::default()
    };
    // Installation explicitly needs a complete copy of the original input.
    let install = if install_busybox {
        Some(if guest_path {
            vfs.executable(path.as_bytes())?
        } else {
            std::fs::read(&path)?
        })
    } else {
        None
    };
    let mut runtime = if let Some(bytes) = &install {
        Runtime::load_with_options(bytes, &argv, &envp, vfs, options)?
    } else if guest_path {
        Runtime::load_file_with_options(
            vfs.open_executable(path.as_bytes())?,
            &argv,
            &envp,
            vfs,
            options,
        )?
    } else {
        let mut file = File::open(&path)?;
        let metadata = file.metadata()?;
        let source = if metadata.is_file() && metadata.len() != 0 {
            trames_elf::Input::file(usize::try_from(metadata.len())?, HostImage(file))?
        } else {
            let mut bytes = Vec::new();
            file.read_to_end(&mut bytes)?;
            trames_elf::Input::owned(bytes)
        };
        Runtime::load_source_with_options(source, &argv, &envp, vfs, options)?
    };
    if android_init {
        runtime.linux.task_limit = trames_distro::android::TASK_LIMIT;
    }
    runtime.linux.trace = trace;
    if let Some(bytes) = install {
        runtime
            .linux
            .vfs
            .install_executable(b"/bin/busybox", &bytes)?;
        for directory in [b"/usr".as_slice(), b"/usr/bin".as_slice()] {
            match runtime.linux.vfs.mkdir_at(-100, directory, 0o755) {
                Ok(()) | Err(trames_vfs::Errno(17)) => {}
                Err(e) => return Err(e.into()),
            }
        }
        for applet in [
            "sh", "ash", "busybox", "echo", "printf", "true", "false", "cat", "wc", "head", "tail",
            "pwd", "ls", "basename", "dirname", "sleep", "kill", "seq", "env", "test", "mkdir",
            "rm", "touch", "chmod", "cp", "mv", "ln", "sync", "dd",
        ] {
            for directory in ["/bin", "/usr/bin"] {
                let alias = format!("{directory}/{applet}");
                if alias != "/bin/busybox" {
                    let expected = runtime.linux.vfs.stat_at(-100, b"/bin/busybox")?;
                    match runtime.linux.vfs.stat_at(-100, alias.as_bytes()) {
                        Ok(stat) if stat[8..16] == expected[8..16] => {}
                        Ok(_) => {
                            return Err(format!(
                                "BusyBox alias already belongs to another inode: {alias}"
                            )
                            .into())
                        }
                        Err(trames_vfs::Errno(2)) => runtime.linux.vfs.import_alias(
                            b"/bin/busybox",
                            alias.as_bytes(),
                            true,
                        )?,
                        Err(e) => return Err(e.into()),
                    }
                }
            }
        }
    }
    if storage_info {
        eprintln!("trames storage: {:?}", runtime.linux.vfs.capacity());
    }
    if pty {
        runtime.enable_terminal(trames_core::Terminal::default())?;
    }
    let _host_terminal = RawTerminal::enter(pty)?;
    runtime.profile_syscalls = metrics;
    if let Some(count) = cpu_count {
        runtime.cpu_count = count;
    }
    let began = std::time::Instant::now();
    let result = runtime.run(&mut HostOutput::new(), budget);
    let synced = runtime.linux.vfs.sync();
    if trace {
        if let Ok(log) = runtime.linux.vfs.syslog(3, 1024 * 1024) {
            if !log.is_empty() {
                eprintln!(
                    "trames guest kernel log:\n{}",
                    String::from_utf8_lossy(&log)
                );
            }
        }
    }
    if metrics {
        let seconds = began.elapsed().as_secs_f64();
        let profile = &runtime.metrics;
        let snapshots = serde_json::json!({
            "cache_hits":profile.parallel_snapshots.cache_hits,"dirty_refreshes":profile.parallel_snapshots.dirty_refreshes,
            "full_rebuilds":profile.parallel_snapshots.full_rebuilds,"full_rebuild_pages":profile.parallel_snapshots.full_rebuild_pages,
            "backing_invalidations":profile.parallel_snapshots.backing_invalidations,"code_invalidations":profile.parallel_snapshots.code_invalidations,
            "source_page_reads":profile.parallel_snapshots.source_page_reads,"incremental_updates":profile.parallel_snapshots.incremental_updates,"incremental_pages":profile.parallel_snapshots.incremental_pages
        });
        eprintln!(
            "trames native metrics: {}",
            serde_json::to_string(&profile.native)?
        );
        eprintln!(
            "trames metrics: {}",
            serde_json::json!({
                "backend":backend,"instructions":profile.instructions,"seconds":seconds,
                "runtime_error":result.as_ref().err().map(ToString::to_string),
                "gpu_compiles":profile.gpu_compiles,"gpu_peer_instructions":profile.gpu_peer_instructions,
                "gpu_peak_pending":profile.gpu_peak_pending,
                "gpu_wait_seconds":profile.gpu_wait_time.as_secs_f64(),
                "gpu_upload_bytes":profile.gpu_transfers.upload_bytes,"gpu_download_bytes":profile.gpu_transfers.download_bytes,
                "gpu_direct_bytes":profile.gpu_transfers.direct_bytes,"gpu_buffered_bytes":profile.gpu_transfers.buffered_bytes,
                "instructions_per_second":profile.instructions as f64/seconds,
                "cpu_seconds":profile.cpu_time.as_secs_f64(),"syscall_seconds":profile.syscall_time.as_secs_f64(),
                "idle_seconds":profile.idle_time.as_secs_f64(),"syscalls":profile.syscalls,
                "proc_refreshes":profile.proc_refreshes,"context_switches":profile.context_switches,
                "decode_lookups":profile.decode_lookups,"decode_misses":profile.decode_misses,"instructions_decoded":profile.instructions_decoded,
                "cpu_count":profile.cpu_count,"parallel_rounds":profile.parallel_rounds,"worker_slices":profile.worker_slices,"worker_chunks":profile.worker_chunks,"worker_syscalls":profile.worker_syscalls,
                "worker_direct_syscalls":profile.worker_direct_syscalls,
                "vm_checkpoint_groups":profile.vm_checkpoint_groups,
                "vm_checkpoint_spaces":profile.vm_checkpoint_spaces,
                "vm_local_syscalls":profile.vm_local_syscalls,
                "persistent_control_checks":profile.persistent_control_checks,
                "worker_futex_wakes":profile.worker_futex_wakes,
                "worker_futex_woken":profile.worker_futex_woken,
                "worker_futex_requeues":profile.worker_futex_requeues,
                "worker_futex_waits":profile.worker_futex_waits,
                "worker_task_resumes":profile.worker_task_resumes,
                "worker_task_yields":profile.worker_task_yields,
                "worker_io_waits":profile.worker_io_waits,
                "worker_service_waits":profile.worker_service_waits,
                "worker_file_syscalls":profile.worker_file_syscalls,
                "worker_socket_syscalls":profile.worker_socket_syscalls,
                "worker_timer_syscalls":profile.worker_timer_syscalls,
                "worker_poll_syscalls":profile.worker_poll_syscalls,
                "worker_uring_syscalls":profile.worker_uring_syscalls,
                "worker_fd_syscalls":profile.worker_fd_syscalls,
                "worker_gpu_calls":profile.worker_gpu_calls,
                "worker_gpu_waits":profile.worker_gpu_waits,
                "disk_reads":profile.disk_reads,"peak_disk_reads":profile.peak_disk_reads,"disk_read_bytes":profile.disk_read_bytes,
                "service_requests":profile.service_requests,"serviced_syscalls":profile.serviced_syscalls,"service_wait_seconds":profile.service_wait_time.as_secs_f64(),
                "dispatch_seconds":profile.parallel_dispatch_time.as_secs_f64(),"stop_seconds":profile.parallel_stop_time.as_secs_f64(),
                "peak_parallel_cpus":profile.peak_parallel_cpus,"peak_parallel_native_calls":profile.peak_parallel_native_calls,"memory_seconds":profile.parallel_memory_time.as_secs_f64(),
                "parallel_snapshots":snapshots
            })
        );
    }
    let exit = result?;
    synced?;
    // Guest execution is finished. Drop its mapped backing publications before
    // synchronous exports request exclusive admission to those same files.
    let vfs = runtime.linux.vfs.host_control_view();
    drop(runtime);
    for (guest, host) in exports {
        let stat = vfs.stat_at(-100, guest.as_bytes())?;
        let mode = u32::from_le_bytes(stat[16..20].try_into().expect("stat mode"));
        if mode & 0o170000 != 0o100000 || mode & 0o400 == 0 {
            return Err("export requires a readable regular guest file".into());
        }
        let mut file = File::options().write(true).create_new(true).open(host)?;
        vfs.export_writer(guest.as_bytes(), &mut file)?;
        file.sync_all()?;
    }
    io::stdout().flush()?;
    io::stderr().flush()?;
    Ok(exit.code)
}

fn main() -> ExitCode {
    match run() {
        Ok(code) => ExitCode::from(code),
        Err(e) => {
            eprintln!("trames-run: {e}");
            ExitCode::from(125)
        }
    }
}
