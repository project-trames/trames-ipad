// SPDX-License-Identifier: GPL-3.0-or-later
import Foundation
import CTrames
public struct LocalStatus: Decodable, Sendable, Equatable {
    public let phase: String
    public let error: String?
    public let exit_code: UInt8?
    public let budget_bytes: UInt64
    public let used_bytes: UInt64
    public let available_bytes: UInt64
    public let volume_total_bytes: UInt64
    public let node_limit: UInt64
    public let nodes_used: UInt64
}
public struct LocalDisplayStatus: Decodable, Sendable {
    public let width: UInt32
    public let height: UInt32
    public let presented: UInt64
}
/// Whole embedding process, shared by the manager and all local sessions.
public struct LocalProcessMemory: Codable, Sendable {
    public let pid: UInt32
    public let resident_bytes: UInt64
    public let physical_footprint_bytes: UInt64?
    public let runtime_workers: UInt64
}
public struct LocalTerminalStatus: Decodable, Sendable {
    public let phase: String
    public let error: String?
    public let exit_code: UInt8?
}
#if TRAMES_ENABLE_ANDROID
public struct AndroidImageDownload: Decodable, Sendable {
    public let filename: String
    public let url: URL
    public let size: UInt64
    public let sha256: String
}
#endif
public struct LocalListeningPort: Decodable, Sendable, Hashable, Identifiable {
    public let port: UInt16
    public let address: String
    public let url: String
    public var id: String { "\(address):\(port)" }
}
public struct LocalHostMount: Sendable, Equatable {
    public let target: String
    public let host: URL
    public let readonly: Bool
    public init(target: String, host: URL, readonly: Bool = false) {
        self.target = target
        self.host = host
        self.readonly = readonly
    }
}
/// Methods are serialized by the frontend; the ABI itself is thread-safe.
public final class LocalSession: @unchecked Sendable {
    private let lock = NSLock()
    private var handle: UInt64
    private var mountLease: SessionMountLease?
    public init(store: URL, rootfs: URL?, total: UInt64, available: UInt64, network: String = "host", useVolumeBudget: Bool = true, muslLibc: URL? = nil, bionicBundle: URL? = nil, glibcBundle: URL? = nil, pureAccelerator: Bool = false, vulkanICD: URL? = nil, memoryBudgetMiB: Int? = nil, processMemoryBudgetMiB: Int? = nil, multipleTerminals: Bool = false, initiallyPaused: Bool = false, storeOwnerLock: URL? = nil, distribution: String = "alpine", initMode: String = "shell", command: [String]? = nil, debianPackages: String? = nil, prepareSystemd: Bool = false, target: String = "linux", environmentConfig: URL? = nil, environmentGrants: URL? = nil, hostMounts: [LocalHostMount] = [], mountLease: SessionMountLease? = nil) throws {
        let maximumMiB = 1 << 28
        guard (1...maximumMiB).contains(memoryBudgetMiB ?? maximumMiB),
              (1...(memoryBudgetMiB ?? maximumMiB)).contains(processMemoryBudgetMiB ?? 1)
        else { throw TramesError.message("Invalid guest memory budget") }
        guard trames_abi_version() == 3 else { throw TramesError.message("Unsupported Trames ABI") }
        var options: [String:Any] = ["store": store.path, "volume_total":total, "volume_available":available, "network":network]
        if let environmentConfig {let data=try Data(contentsOf:environmentConfig);guard data.count<=65536,let text=String(data:data,encoding:.utf8) else{throw TramesError.message("Invalid environment TOML")};options["environment_config"]=text}
        if let environmentGrants {options["environment_grants"]=try String(contentsOf:environmentGrants,encoding:.utf8)}
        if let rootfs { options["rootfs"] = rootfs.path }
        options["distro"] = distribution; options["init"] = initMode; options["target"] = target
        if let command { options["command"] = command }
        if let debianPackages { options["debian_setup"] = ["packages":debianPackages,"systemd":prepareSystemd] }
        if let muslLibc { options["musl_libc"] = muslLibc.path }
        #if TRAMES_ENABLE_ANDROID
        if let bionicBundle { options["bionic_bundle"] = bionicBundle.path }
        #endif
        if let glibcBundle {options["glibc_bundle"] = glibcBundle.path}
        if let memoryBudgetMiB { options["memory_budget_bytes"] = UInt64(memoryBudgetMiB) << 20 }
        if let processMemoryBudgetMiB {
            options["process_memory_budget_bytes"] = UInt64(processMemoryBudgetMiB) << 20
        }
        options["pure_accelerator"] = pureAccelerator
        options["wayland"] = true
        #if TRAMES_ENABLE_ANDROID
        if target == "android" {options["vulkan_accelerator"] = true}
        #endif
        if let launcher = Bundle.main.url(forResource: "trames-xwayland", withExtension: nil, subdirectory: "GuestVulkan") {
            options["xwayland_launcher"] = launcher.path
        }
        options["multiple_terminals"] = multipleTerminals
        options["initially_paused"] = initiallyPaused
        if let storeOwnerLock {options["store_owner_lock"] = storeOwnerLock.path}
        if let vulkanICD { options["vulkan_accelerator"] = true; options["vulkan_icd"] = vulkanICD.path }
        if let driver = Bundle.main.url(forResource: "trames_drv_video", withExtension: "so", subdirectory: "GuestVideo") {
            options["video_driver"] = driver.path
        }
        if let audioPlugin = Bundle.main.url(forResource: "libasound_module_pcm_trames", withExtension: "so", subdirectory: "GuestAudio") {
            options["audio_plugin"] = audioPlugin.path
        }
        options["budget_bytes"] = useVolumeBudget ? total : UInt64(16) << 30
        options["timezone"] = try LocalTimezone().options
        if !hostMounts.isEmpty {
            options["host_mounts"] = hostMounts.map { ["target": $0.target, "host": $0.host.path, "readonly": $0.readonly] }
        }
        let data = try JSONSerialization.data(withJSONObject: options)
        handle = data.withUnsafeBytes { trames_session_open($0.bindMemory(to: UInt8.self).baseAddress, UInt32($0.count)) }
        guard handle != 0 else {
            mountLease?.release()
            throw Self.lastError()
        }
        self.mountLease = mountLease ?? SessionMountLease()
    }
    deinit { close() }
    public static func environmentConfig(_ request:[String:Any]) throws -> Data {
        let input=try JSONSerialization.data(withJSONObject:request);var output=[UInt8](repeating:0,count:65536)
        let count=input.withUnsafeBytes{p in output.withUnsafeMutableBufferPointer{b in trames_environment_config(p.bindMemory(to:UInt8.self).baseAddress,UInt32(p.count),b.baseAddress,UInt32(b.count))}}
        guard count>=0 else{throw lastError()};return Data(output.prefix(Int(count)))
    }
    public static func reset(store: URL, storeOwnerLock: URL? = nil) async throws {
        var options=["store":store.path]
        if let storeOwnerLock {options["store_owner_lock"] = storeOwnerLock.path}
        let data=try JSONSerialization.data(withJSONObject:options)
        let began=Date()
        while true {
            let result = await Task.detached(priority: .userInitiated) {
                let value=data.withUnsafeBytes { trames_environment_reset($0.bindMemory(to:UInt8.self).baseAddress,UInt32($0.count)) }
                if value < 0 { return Result<Int32,Error>.failure(lastError()) }
                return Result<Int32,Error>.success(value)
            }.value
            if try result.get() == 0 { return }
            guard Date().timeIntervalSince(began)<10 else {throw TramesError.message("Linux 环境仍在关闭，请稍后重试")}
            try await Task.sleep(for:.milliseconds(20))
        }
    }
    #if TRAMES_ENABLE_ANDROID
    public static func androidImages(rootfs: URL) throws -> [AndroidImageDownload] {
        let path=Data(rootfs.path.utf8)
        var output=[UInt8](repeating:0,count:65536)
        let count=path.withUnsafeBytes { p in output.withUnsafeMutableBufferPointer { b in
            trames_android_package_plan(p.bindMemory(to:UInt8.self).baseAddress,UInt32(p.count),b.baseAddress,UInt32(b.count))
        }}
        guard count>=0 else {throw lastError()}
        if count==0 {return []}
        struct Plan:Decodable {let images:[AndroidImageDownload]}
        return try JSONDecoder().decode(Plan.self,from:Data(output.prefix(Int(count)))).images
    }
    #endif
    public static func install(store: URL, rootfs: URL, total: UInt64, available: UInt64, muslLibc: URL? = nil, storeOwnerLock: URL? = nil, distribution: String = "alpine", sha256: String? = nil, androidImages: URL? = nil, progress:(@Sendable(InstallationProgress)->Void)? = nil) throws {
        var options: [String:Any] = ["store":store.path, "rootfs":rootfs.path, "volume_total":total, "volume_available":available]
        if let muslLibc { options["musl_libc"] = muslLibc.path }
        options["distro"] = distribution
        #if TRAMES_ENABLE_ANDROID
        options["target"] = distribution == "android" ? "android" : "linux"
        if let androidImages {options["android_images"] = androidImages.path}
        #else
        options["target"] = "linux"
        #endif
        if let sha256 { options["rootfs_sha256"] = sha256 }
        if let storeOwnerLock { options["store_owner_lock"] = storeOwnerLock.path }
        let data = try JSONSerialization.data(withJSONObject: options)
        let observer=progress.map(InstallationCallback.init)
        let result=withExtendedLifetime(observer) {
            data.withUnsafeBytes { bytes -> Int32 in
                if let observer {
                    return trames_environment_install_progress(bytes.bindMemory(to:UInt8.self).baseAddress,UInt32(bytes.count),installationCallback,Unmanaged.passUnretained(observer).toOpaque())
                }
                return trames_environment_install(bytes.bindMemory(to:UInt8.self).baseAddress,UInt32(bytes.count))
            }
        }
        if let failure=observer?.failure {throw failure}
        try Task.checkCancellation()
        if result < 0 { throw lastError() }
    }
    public func close() {
        lock.lock(); defer { lock.unlock() }
        if handle != 0 { _ = trames_session_close(handle); handle = 0 }
        mountLease?.release()
        mountLease = nil
    }
    func currentHandle() throws -> UInt64 {
        lock.lock(); defer { lock.unlock() }
        guard handle != 0 else { throw TramesError.message("Local session closed") }; return handle
    }
    #if TRAMES_ENABLE_ANDROID
    public func captureAndroidLogcat() throws {
        guard trames_session_android_logcat(try currentHandle()) == 0 else {throw Self.lastError()}
    }
    #endif
    public func webProxyPort() throws -> UInt16 {
        let port = trames_session_web_proxy_port(try currentHandle())
        guard port > 0 && port <= Int32(UInt16.max) else { throw Self.lastError() }
        return UInt16(port)
    }
    public func listeningPorts() throws -> [LocalListeningPort] {
        let h = try currentHandle()
        var data = Data(count: 16384)
        let count = data.withUnsafeMutableBytes {
            trames_session_listening_ports(h, $0.bindMemory(to: UInt8.self).baseAddress, UInt32($0.count))
        }
        guard count >= 0 else { throw Self.lastError() }
        data.count = Int(count)
        return try JSONDecoder().decode([LocalListeningPort].self, from: data)
    }
    public func send(_ data: Data, terminal: UInt64 = 1) throws -> Int {
        guard data.count <= 65536 else { throw TramesError.message("Input chunk exceeds 64 KiB") }
        let h = try currentHandle()
        let count = data.withUnsafeBytes { trames_session_terminal_input(h, terminal, $0.bindMemory(to: UInt8.self).baseAddress, UInt32($0.count)) }
        guard count >= 0 else { throw Self.lastError() }; return Int(count)
    }
    public func receive(terminal: UInt64 = 1) throws -> Data {
        let h = try currentHandle()
        var data = Data(count: 65536)
        let count = data.withUnsafeMutableBytes { trames_session_terminal_output(h, terminal, $0.bindMemory(to: UInt8.self).baseAddress, UInt32($0.count)) }
        guard count >= 0 else { throw Self.lastError() }; data.count = Int(count); return data
    }
    public func status() throws -> LocalStatus {
        let h = try currentHandle()
        var data = Data(count: 8192)
        let count = data.withUnsafeMutableBytes { trames_session_status(h, $0.bindMemory(to: UInt8.self).baseAddress, UInt32($0.count)) }
        guard count >= 0 else { throw Self.lastError() }; data.count = Int(count)
        return try JSONDecoder().decode(LocalStatus.self, from: data)
    }
    /// Explicit diagnostic; safe before opening or after closing the last session.
    public static func processMemory() throws -> LocalProcessMemory {
        var data = Data(count: 4096)
        let count = data.withUnsafeMutableBytes {
            trames_process_memory($0.bindMemory(to: UInt8.self).baseAddress, UInt32($0.count))
        }
        guard count >= 0 else { throw Self.lastError() }; data.count = Int(count)
        return try JSONDecoder().decode(LocalProcessMemory.self, from: data)
    }
    public func resize(columns: Int, rows: Int, terminal: UInt64 = 1) throws {
        guard (1...4096).contains(columns), (1...4096).contains(rows) else { return }
        if trames_session_terminal_resize(try currentHandle(), terminal, UInt16(rows), UInt16(columns)) < 0 { throw Self.lastError() }
    }
    public func openTerminal() throws -> UInt64 {
        let id=trames_session_terminal_open(try currentHandle())
        guard id != 0 else { throw Self.lastError() }; return id
    }
    public func closeTerminal(_ terminal: UInt64) throws {
        if trames_session_terminal_close(try currentHandle(), terminal) < 0 { throw Self.lastError() }
    }
    public func terminalStatus(_ terminal: UInt64) throws -> LocalTerminalStatus {
        var data=Data(count:8192)
        let handle=try currentHandle()
        let count=data.withUnsafeMutableBytes { trames_session_terminal_status(handle, terminal, $0.bindMemory(to:UInt8.self).baseAddress, UInt32($0.count)) }
        guard count >= 0 else {throw Self.lastError()};data.count=Int(count)
        return try JSONDecoder().decode(LocalTerminalStatus.self,from:data)
    }
    public func suspendGPU(_ value: Bool) throws {
        if trames_session_gpu_suspended(try currentHandle(), value ? 1 : 0) < 0 { throw Self.lastError() }
    }
    public func pause(_ value: Bool) throws {
        if trames_session_pause(try currentHandle(), value ? 1 : 0) < 0 { throw Self.lastError() }
    }
    /// Native CAMetalLayer only, configured and attached by the app main thread.
    public func attachDisplay(layer: UnsafeMutableRawPointer, width: UInt32, height: UInt32) throws {
        if trames_session_display_attach(try currentHandle(), layer, width, height) < 0 { throw Self.lastError() }
    }
    public func detachDisplay() throws {
        if trames_session_display_detach(try currentHandle()) < 0 { throw Self.lastError() }
    }
    public func displayStatus() throws -> LocalDisplayStatus {
        var data = Data(count: 512)
        let h = try currentHandle()
        let count = data.withUnsafeMutableBytes { trames_session_display_status(h, $0.bindMemory(to: UInt8.self).baseAddress, UInt32($0.count)) }
        guard count >= 0 else { throw Self.lastError() }; data.count = Int(count)
        return try JSONDecoder().decode(LocalDisplayStatus.self, from: data)
    }
    /// Live hot-mount on a running session; call on a background queue.
    public func mountHost(_ mount: LocalHostMount, scopedURL: URL? = nil) throws {
        let payload: [String: Any] = ["target": mount.target, "host": mount.host.path, "readonly": mount.readonly]
        let data = try JSONSerialization.data(withJSONObject: payload)
        guard data.count <= 65536 else { throw TramesError.message("Mount request exceeds 64 KiB") }
        let h = try currentHandle()
        let result = data.withUnsafeBytes {
            trames_session_mount_host(h, $0.bindMemory(to: UInt8.self).baseAddress, UInt32($0.count))
        }
        if result < 0 {
            scopedURL?.stopAccessingSecurityScopedResource()
            throw Self.lastError()
        }
        if let scopedURL {
            lock.lock()
            let lease = mountLease
            lock.unlock()
            lease?.retain(scopedURL, for: mount.target)
        }
    }
    /// Live hot-unmount on a running session; call on a background queue.
    public func unmountHost(target: String) throws {
        let data = try JSONSerialization.data(withJSONObject: ["target": target])
        guard data.count <= 65536 else { throw TramesError.message("Unmount request exceeds 64 KiB") }
        let h = try currentHandle()
        let result = data.withUnsafeBytes {
            trames_session_unmount_host(h, $0.bindMemory(to: UInt8.self).baseAddress, UInt32($0.count))
        }
        if result < 0 { throw Self.lastError() }
        lock.lock()
        let lease = mountLease
        lock.unlock()
        lease?.release(target: target)
    }
    /// Blocking coordinator update; caller runs it off the main queue after resuming.
    public func synchronizeTimezone(_ zone: TimeZone = .current) throws {
        let data = try JSONSerialization.data(withJSONObject: LocalTimezone(zone).options)
        guard data.count <= 65536 else { throw TramesError.message("Timezone request exceeds 64 KiB") }
        let h = try currentHandle()
        let result = data.withUnsafeBytes {
            trames_session_timezone(h, $0.bindMemory(to: UInt8.self).baseAddress, UInt32($0.count))
        }
        if result < 0 { throw Self.lastError() }
    }
    /// Conditional editor commit with a receipt; call on a background queue.
    public func commitFileEdit(guest:String,host:URL,expectedInode:UInt64,expectedSHA256:String,replacementSHA256:String) throws -> UInt64 {
        let h=try currentHandle()
        let options:[String:Any]=["guest":guest,"host":host.path,"export":false,"replace":true,"expected":["inode":expectedInode,"sha256":expectedSHA256,"replacement_sha256":replacementSHA256] as [String:Any]]
        let data=try JSONSerialization.data(withJSONObject:options)
        guard data.count<=65536 else {throw TramesError.message("Edit request too large")}
        let inode=data.withUnsafeBytes {trames_session_commit_edit(h,$0.bindMemory(to:UInt8.self).baseAddress,UInt32($0.count))}
        guard inode != 0 else {throw Self.lastError()};return inode
    }
    /// Blocking transfer; caller coordinates the selected URL on a background queue.
    public func transfer(guest: String, host: URL, export: Bool, maximumBytes: UInt64? = nil) throws {
        let h = try currentHandle()
        var options: [String:Any] = ["guest":guest, "host":host.path, "export":export]
        if let maximumBytes { options["maximum_bytes"] = maximumBytes }
        let data = try JSONSerialization.data(withJSONObject: options)
        guard data.count <= 65536 else { throw TramesError.message("Transfer request too large") }
        let result = data.withUnsafeBytes { trames_session_transfer(h, $0.bindMemory(to: UInt8.self).baseAddress, UInt32($0.count)) }
        if result < 0 { throw Self.lastError() }
    }
    public func transferAsync(guest: String, host: URL, export: Bool, maximumBytes: UInt64? = nil, authorization: RevocableAccess? = nil, replace: Bool = false) async throws {
        guard guest.utf8.count <= 4096, host.path.utf8.count <= 4096 else { throw TramesError.message("Transfer path exceeds 4 KiB") }
        let h = try currentHandle()
        let token = trames_session_transfer_begin(h)
        guard token != 0 else { throw Self.lastError() }
        let registration = authorization?.register { _ = trames_session_transfer_cancel(h, token) }
        defer { if let registration { authorization?.unregister(registration) } }
        var options: [String:Any] = ["guest":guest, "host":host.path, "export":export, "token":token, "replace":replace]
        if let maximumBytes { options["maximum_bytes"] = maximumBytes }
        let data = try JSONSerialization.data(withJSONObject: options)
        try await withTaskCancellationHandler(operation: {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void,Error>) in
                DispatchQueue.global(qos: .userInitiated).async {
                    let result = data.withUnsafeBytes { trames_session_transfer(h, $0.bindMemory(to: UInt8.self).baseAddress, UInt32($0.count)) }
                    if result < 0 { continuation.resume(throwing: Self.lastError()) }
                    else { continuation.resume() }
                }
            }
        }, onCancel: { _ = trames_session_transfer_cancel(h, token) })
    }
    static func lastError() -> Error {
        var bytes = [UInt8](repeating: 0, count: 8192)
        let count = trames_last_error(&bytes, UInt32(bytes.count))
        return TramesError.message(count > 0 ? String(decoding: bytes.prefix(Int(count)), as: UTF8.self) : "Local runtime error")
    }
}
