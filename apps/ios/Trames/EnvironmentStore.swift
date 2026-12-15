// SPDX-License-Identifier: GPL-3.0-or-later
import Foundation
import CryptoKit
import TramesKit
actor EnvironmentStore {
    static let archiveURL = URL(string: "https://dl-cdn.alpinelinux.org/alpine/v3.22/releases/aarch64/alpine-minirootfs-3.22.6-aarch64.tar.gz")!
    static let debianURL = URL(string: "https://raw.githubusercontent.com/debuerreotype/docker-debian-artifacts/e36653f9967231373aeba7cff2102fd004ac4f4a/trixie/slim/oci/blobs/rootfs.tar.gz")!
    static func muslLibrary() throws -> URL {
        guard let url = Bundle.main.url(forResource:"libc",withExtension:"so",subdirectory:"GuestMusl") else {throw TramesError.message("Missing bundled Linux library")}
        return url
    }
    #if TRAMES_ENABLE_ANDROID
    static func bionicBundle() throws -> URL {
        guard let manifest = Bundle.main.url(forResource:"manifest",withExtension:"json",subdirectory:"GuestBionic") else {throw TramesError.message("Missing bundled Android library adapter")}
        return manifest.deletingLastPathComponent()
    }
    #endif
    nonisolated let root: URL
    nonisolated let authorizationRoot: URL
    nonisolated let mountStore: MountStore
    private var failedMountIDsByEnvironment: [String: Set<UUID>] = [:]
    static func glibcBundle() throws -> URL {
        guard let manifest=Bundle.main.url(forResource:"manifest",withExtension:"json",subdirectory:"GuestGlibc") else {throw TramesError.message("Missing bundled Debian library adapter")}
        return manifest.deletingLastPathComponent()
    }
    private var generation: UInt64 = 0
    private var resetting = false
    private var starting = false
    private var preparation: LocalSession?
    private var preparationPaused=false
    init(storageRoot:URL? = nil) throws {
        let privateRoot=try storageRoot ?? FileManager.default.url(for:.applicationSupportDirectory,in:.userDomainMask,appropriateFor:nil,create:true).appendingPathComponent("Trames",isDirectory:true)
        let sharedRoot=storageRoot == nil ? RootfsLocations.sharedRoot : nil
        authorizationRoot=privateRoot
        try FileManager.default.createDirectory(at:privateRoot,withIntermediateDirectories:true)
        mountStore = try MountStore(directory: privateRoot)
        let newCatalog = !FileManager.default.fileExists(atPath:privateRoot.appendingPathComponent("roots.json").path) && !FileManager.default.fileExists(atPath:(sharedRoot ?? privateRoot).appendingPathComponent("roots.json").path)
        root=try RootfsLocations.prepare(privateRoot:privateRoot,sharedRoot:sharedRoot)
        if storageRoot == nil {UserDefaults.standard.set(root==RootfsLocations.sharedRoot,forKey:"rootfsFileProviderAvailable")}
        try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true)
        try FileManager.default.createDirectory(at:root.appendingPathComponent("environments",isDirectory:true),withIntermediateDirectories:true)
        if !FileManager.default.fileExists(atPath:root.appendingPathComponent("roots.json").path) {try RootfsCatalog.alpine.save(root)}
        if newCatalog {
            let uuid=UUID().uuidString.lowercased(),profiles=root.appendingPathComponent("profiles",isDirectory:true)
            try FileManager.default.createDirectory(at:profiles,withIntermediateDirectories:true)
            try LocalSession.environmentConfig(["action":"defaults","distribution":"alpine","name":"Alpine","uuid":uuid]).write(to:profiles.appendingPathComponent("alpine.toml"),options:.atomic)
            try LocalSession.environmentConfig(["action":"grant","uuid":uuid,"clipboard":true]).write(to:privateRoot.appendingPathComponent("grants-alpine.toml"),options:.atomic)
        }
    }
    func profiles() throws -> [RootfsEnvironment] {
        try RootfsCatalog.load(root).environments.map { entry in
            var profile=entry;let path=configuration(entry)
            if FileManager.default.fileExists(atPath:path.path) {
                let text=try String(contentsOf:path,encoding:.utf8)
                let value=try JSONSerialization.jsonObject(with:LocalSession.environmentConfig(["action":"decode","toml":text])) as? [String:Any]
                profile.initMode=(value?["boot"] as? [String:Any])?["mode"] as? String
            }
            return profile
        }
    }
    private func ownerLock(_ profile:RootfsEnvironment) -> URL {
        authorizationRoot.appendingPathComponent(profile.id=="alpine" ? "environment-owner.lock" : "environment-\(profile.id)-owner.lock")
    }
    private func source(_ profile:RootfsEnvironment) -> URL {authorizationRoot.appendingPathComponent("rootfs-\(profile.id).archive")}
    #if TRAMES_ENABLE_ANDROID
    private func androidImages(archive:URL,diagnostics:PreparationDiagnostics) async throws -> URL? {
        let images=try await Task.detached(priority:.userInitiated) {try LocalSession.androidImages(rootfs:archive)}.value
        guard !images.isEmpty else {return nil}
        let cache=authorizationRoot.appendingPathComponent("android-images",isDirectory:true)
        try FileManager.default.createDirectory(at:cache,withIntermediateDirectories:true)
        for image in images {
            try Task.checkCancellation()
            let destination=cache.appendingPathComponent(image.filename)
            if try await Self.verifiedAndroidImage(destination,image:image,diagnostics:diagnostics) {continue}
            diagnostics.report(InstallationProgress(stage:"download",item:image.filename,total:image.size))
            let (temporary,response)=try await ConnectivityRetry.download(from:image.url,progress:{done,total in
                diagnostics.report(InstallationProgress(stage:"download",item:image.filename,completed:UInt64(max(0,done)),total:total>0 ? UInt64(total) : image.size))
            })
            defer {try? FileManager.default.removeItem(at:temporary)}
            guard (response as? HTTPURLResponse)?.statusCode==200,try await Self.verifiedAndroidImage(temporary,image:image,diagnostics:diagnostics) else {throw TramesError.message(L10n.text("Android 镜像大小或 SHA-256 校验失败"))}
            try Task.checkCancellation()
            // An invalid cached file is replaced only after the complete new
            // download passes. Every environment keeps separate writable data.
            if FileManager.default.fileExists(atPath:destination.path) {try FileManager.default.removeItem(at:destination)}
            try FileManager.default.moveItem(at:temporary,to:destination)
        }
        return cache
    }
    private nonisolated static func verifiedAndroidImage(_ file:URL,image:AndroidImageDownload,diagnostics:PreparationDiagnostics) async throws -> Bool {
        let task=Task.detached(priority:.utility) {
            guard FileManager.default.fileExists(atPath:file.path),(try file.resourceValues(forKeys:[.fileSizeKey])).fileSize.map(UInt64.init)==image.size else {return false}
            let handle=try FileHandle(forReadingFrom:file);defer {try? handle.close()}
            var hash=SHA256()
            var completed:UInt64=0,last=Date()
            diagnostics.report(InstallationProgress(stage:"verify_cache",item:image.filename,total:image.size))
            while let bytes=try handle.read(upToCount:65536),!bytes.isEmpty {
                try Task.checkCancellation();hash.update(data:bytes);completed+=UInt64(bytes.count)
                if Date().timeIntervalSince(last)>=0.5 {
                    last=Date();diagnostics.report(InstallationProgress(stage:"verify_cache",item:image.filename,completed:completed,total:image.size))
                }
            }
            let valid=hash.finalize().map {String(format:"%02x",$0)}.joined()==image.sha256
            if valid {diagnostics.report(InstallationProgress(stage:"verified",item:image.filename,completed:completed,total:image.size))}
            return valid
        }
        return try await withTaskCancellationHandler(operation:{try await task.value},onCancel:{task.cancel()})
    }
    #endif
    func create(name:String,distribution:String,initMode:String,packages:String,archive:URL?,sha256:String?,configuration:EnvironmentConfiguration? = nil) async throws -> RootfsEnvironment {
        guard !resetting else {throw TramesError.message(L10n.text("环境仍在准备，请稍后再试"))}
        let name=name.trimmingCharacters(in:.whitespacesAndNewlines)
        #if TRAMES_ENABLE_ANDROID
        let allowedDistributions = ["alpine", "debian", "custom", "android"]
        #else
        let allowedDistributions = ["alpine", "debian", "custom"]
        #endif
        guard !name.isEmpty,name.utf8.count<=255,!name.contains("/"),!name.utf8.contains(0),allowedDistributions.contains(distribution),["shell","systemd"].contains(initMode),["minimal","standard","development"].contains(packages),distribution != "alpine" || initMode=="shell" else {throw TramesError.message(L10n.text("环境配置无效"))}
        #if TRAMES_ENABLE_ANDROID
        if distribution == "android", initMode != "shell" {throw TramesError.message("Android uses its own init")}
        #endif
        let digest=sha256?.trimmingCharacters(in:.whitespacesAndNewlines).lowercased()
        if let digest,!digest.isEmpty, digest.count != 64 || !digest.allSatisfy({$0.isHexDigit && $0.isASCII}) {throw TramesError.message(L10n.text("SHA-256 应为 64 位十六进制字符"))}
        let id=UUID().uuidString.lowercased()
        #if TRAMES_ENABLE_ANDROID
        let targetName = distribution == "android" ? "android" : "linux"
        let usesCustomArchive = ["custom","android"].contains(distribution)
        #else
        let targetName = "linux"
        let usesCustomArchive = distribution == "custom"
        #endif
        let profile=RootfsEnvironment(id:id,name:name,store:"environments/\(id)",distribution:distribution,initMode:initMode,packages:packages,needsSetup:distribution=="debian" && (packages != "minimal" || initMode=="systemd"),sourceSHA256:digest?.isEmpty == false ? digest : nil,target:targetName)
        _=try profile.storeURL(in:root)
        if usesCustomArchive {
            guard let archive else {throw TramesError.message(L10n.text("请选择 ARM64 Linux rootfs 压缩包"))}
            try await ScopedFiles.stage(selected:archive,destination:source(profile))
        }
        do {
            guard !resetting else {throw TramesError.message(L10n.text("环境仍在准备，请稍后再试"))}
            let previous=try profiles()
            guard previous.count<64 else {throw TramesError.message(L10n.text("环境数量已达上限"))}
            if var configuration {
                guard configuration.string("environment.type")==profile.bootTarget else {throw TramesError.message(L10n.text("导入配置的系统类型与此环境不一致"))}
                #if TRAMES_ENABLE_ANDROID
                let bootModeValue = distribution=="android" ? "android":initMode
                #else
                let bootModeValue = initMode
                #endif
                configuration.set("environment.uuid",.string(id));configuration.set("environment.name",.string(name));configuration.set("image.distribution",.string(distribution));configuration.set("image.sha256",.string(digest ?? ""));configuration.set("boot.mode",.string(bootModeValue))
                let path=self.configuration(profile);try FileManager.default.createDirectory(at:path.deletingLastPathComponent(),withIntermediateDirectories:true)
                try configuration.toml().write(to:path,options:.atomic)
            } else {try writeConfiguration(profile)}
            try LocalSession.environmentConfig(["action":"grant","uuid":profile.id,"clipboard":true]).write(to:grants(profile),options:.atomic)
            try RootfsCatalog(version:1,environments:previous+[profile]).save(root)
        } catch {try? FileManager.default.removeItem(at:source(profile));throw error}
        return profile
    }
    private func grants(_ profile:RootfsEnvironment)->URL {authorizationRoot.appendingPathComponent("grants-\(profile.id).toml")}
    private func configuration(_ profile:RootfsEnvironment)->URL {root.appendingPathComponent("profiles",isDirectory:true).appendingPathComponent(profile.id+".toml")}
    private func writeConfiguration(_ profile:RootfsEnvironment) throws {
        let path=configuration(profile);try FileManager.default.createDirectory(at:path.deletingLastPathComponent(),withIntermediateDirectories:true)
        try LocalSession.environmentConfig(["action":"defaults","distribution":profile.distro,"name":profile.name,"uuid":profile.id,"init":profile.boot]).write(to:path,options:.atomic)
    }
    private func replace(_ profile:RootfsEnvironment) throws {
        try RootfsCatalog(version:1,environments:profiles().map {$0.id==profile.id ? profile : $0}).save(root)
    }
    private func configurationFiles(_ profile:RootfsEnvironment)->EnvironmentConfigurationFiles {
        EnvironmentConfigurationFiles(configuration:configuration(profile),authorization:grants(profile))
    }
    func configurationSnapshot(_ profile:RootfsEnvironment) throws -> EnvironmentConfigurationSnapshot {
        let defaults=try LocalSession.environmentConfig(["action":"defaults","distribution":profile.distro,"name":profile.name,"uuid":UUID().uuidString.lowercased(),"init":profile.boot])
        return try configurationFiles(profile).load(defaults:defaults)
    }
    func saveConfiguration(_ profile:RootfsEnvironment,document:EnvironmentConfiguration,permissions:[String:Bool],replacing snapshot:EnvironmentConfigurationSnapshot) throws -> EnvironmentConfigurationSnapshot {
        guard !starting,!resetting else {throw TramesError.message(L10n.text("环境仍在准备，请稍后再试"))}
        let saved=try configurationFiles(profile).save(document,permissions:permissions,replacing:snapshot)
        if profile.distro=="debian",saved.document.string("boot.mode")=="systemd",snapshot.document.string("boot.mode") != "systemd" {
            var next=profile;next.needsSetup=true;try replace(next)
        }
        return saved
    }
    func exportedConfiguration(_ profile:RootfsEnvironment,document:EnvironmentConfiguration) throws -> URL {
        let directory=FileManager.default.temporaryDirectory.appendingPathComponent("environment-config-exports",isDirectory:true)
        try FileManager.default.createDirectory(at:directory,withIntermediateDirectories:true)
        let path=directory.appendingPathComponent(profile.id+"-env.toml");try document.toml().write(to:path,options:.atomic);return path
    }
    func pausePreparation(_ paused:Bool) {preparationPaused=paused;try? preparation?.pause(paused)}
    func delete(_ requested:RootfsEnvironment) async throws {
        guard !starting,!resetting else {throw TramesError.message(L10n.text("环境仍在准备，请稍后再试"))}
        let catalog=try RootfsCatalog.load(root)
        guard let profile=catalog.environments.first(where:{$0.id==requested.id}) else {throw RootfsCatalogError.noSuchItem}
        resetting=true;generation &+= 1;defer {resetting=false}
        // The native reset waits for the same owner lock as every store open.
        try await LocalSession.reset(store:profile.storeURL(in:root),storeOwnerLock:ownerLock(profile))
        try RootfsCatalog(version:1,environments:catalog.environments.filter{$0.id != profile.id}).save(root)
        try RootfsEditStore(root:root).discard(environment:profile.id)
        for path in [configuration(profile),grants(profile),source(profile)] {
            if FileManager.default.fileExists(atPath:path.path) {try FileManager.default.removeItem(at:path)}
        }
        await mountStore.deleteConfiguration(for: profile.id)
        failedMountIDsByEnvironment.removeValue(forKey: profile.id)
        // Retain the lock inode so concurrent openers always share one lock.
    }
    func failedMountIDs(for environmentID: String) -> Set<UUID> {
        failedMountIDsByEnvironment[environmentID] ?? []
    }
    func start(profile:RootfsEnvironment? = nil,useVolumeBudget:Bool,vulkan:Bool=false,memoryBudgetMiB:Int?=nil,processMemoryBudgetMiB:Int?=nil,maintenance:Bool=false,output:@escaping @Sendable(Data)->Void = {_ in}) async throws -> LocalSession {
        guard !resetting,!starting else {throw TramesError.message(L10n.text("环境仍在准备，请稍后再试"))}
        starting=true;defer {starting=false}
        let availableProfiles=try profiles(),requested=profile?.id ?? availableProfiles.first?.id
        guard var profile=availableProfiles.first(where:{$0.id==requested}) else {throw RootfsCatalogError.noSuchItem}
        let began=generation
        let diagnostics=PreparationDiagnostics(environment:profile.name,output:output)
        do {
            let musl=profile.distro=="alpine" ? try Self.muslLibrary() : nil
            #if TRAMES_ENABLE_ANDROID
            let bionic=profile.bootTarget=="android" ? try Self.bionicBundle() : nil
            #else
            let bionic:URL?=nil
            #endif
            let glibc=profile.bootTarget=="linux" && profile.distro != "alpine" ? try Self.glibcBundle() : nil
            let active=try profile.storeURL(in:root)
            let lock=ownerLock(profile)
            let values=try root.resourceValues(forKeys:[.volumeTotalCapacityKey,.volumeAvailableCapacityForImportantUsageKey])
            guard let total=values.volumeTotalCapacity,let available=values.volumeAvailableCapacityForImportantUsage,total>0,available>=0 else {throw TramesError.message("Cannot determine device storage capacity")}
            if !FileManager.default.fileExists(atPath:active.path) {
                let staging=root.appendingPathComponent("install-\(UUID().uuidString)",isDirectory:true)
                do {
                    let archive:URL
                    #if TRAMES_ENABLE_ANDROID
                    let isImportedArchive=["custom","android"].contains(profile.distro)
                    #else
                    let isImportedArchive=profile.distro=="custom"
                    #endif
                    if isImportedArchive {archive=source(profile)}
                    else {
                        output(Data(L10n.text("正在下载 %@…\r\n", String(describing: profile.name)).utf8))
                        let name=profile.name
                        let (download,response)=try await ConnectivityRetry.download(from:profile.distro=="debian" ? Self.debianURL : Self.archiveURL,progress:{done,total in
                            diagnostics.report(InstallationProgress(stage:"download",item:name,completed:UInt64(max(0,done)),total:UInt64(max(0,total))))
                        })
                        guard (response as? HTTPURLResponse)?.statusCode==200,(try download.resourceValues(forKeys:[.fileSizeKey])).fileSize ?? Int.max <= 64*1024*1024 else {try? FileManager.default.removeItem(at:download);throw TramesError.message(L10n.text("rootfs 下载无效"))}
                        archive=download
                    }
                    defer {if !isImportedArchive {try? FileManager.default.removeItem(at:archive)}}
                    try Task.checkCancellation();guard generation==began,!resetting else {throw CancellationError()}
                    let distribution=profile.distro,sha=profile.sourceSHA256
                    #if TRAMES_ENABLE_ANDROID
                    let images=distribution=="android" ? try await androidImages(archive:archive,diagnostics:diagnostics) : nil
                    #else
                    let images:URL?=nil
                    #endif
                    try Task.checkCancellation();guard generation==began,!resetting else {throw CancellationError()}
                    diagnostics.report(InstallationProgress(stage:"queued",item:profile.name))
                    let task=Task.detached(priority:.userInitiated) {
                        #if TRAMES_ENABLE_ANDROID
                        try LocalSession.install(store:staging,rootfs:archive,total:UInt64(total),available:UInt64(available),muslLibc:musl,storeOwnerLock:lock,distribution:distribution,sha256:sha,androidImages:images,progress:{diagnostics.report($0)})
                        #else
                        try LocalSession.install(store:staging,rootfs:archive,total:UInt64(total),available:UInt64(available),muslLibc:musl,storeOwnerLock:lock,distribution:distribution,sha256:sha,progress:{diagnostics.report($0)})
                        #endif
                    }
                    try await withTaskCancellationHandler(operation:{try await task.value},onCancel:{task.cancel()})
                    try Task.checkCancellation();guard generation==began,!resetting else {throw CancellationError()}
                    diagnostics.report(InstallationProgress(stage:"publish",item:profile.name))
                    try FileManager.default.createDirectory(at:active.deletingLastPathComponent(),withIntermediateDirectories:true)
                    try FileManager.default.moveItem(at:staging,to:active)
                } catch {try? FileManager.default.removeItem(at:staging);throw error}
            }
            let icd=Bundle.main.url(forResource:"libtrames_vulkan_icd",withExtension:"so",subdirectory:"GuestVulkan")
            if profile.needsSetup==true,!maintenance {
                diagnostics.report(InstallationProgress(stage:"packages",item:profile.name))
                output(Data(L10n.text("正在准备 Debian 软件，请保持应用前台；输出会实时显示。\r\n").utf8))
                let setup=try LocalSession(store:active,rootfs:nil,total:UInt64(total),available:UInt64(available),glibcBundle:glibc,pureAccelerator:true,vulkanICD:icd,memoryBudgetMiB:memoryBudgetMiB,processMemoryBudgetMiB:processMemoryBudgetMiB,initiallyPaused:preparationPaused,storeOwnerLock:lock,distribution:"debian",debianPackages:profile.packages ?? "standard",prepareSystemd:profile.boot=="systemd",environmentConfig:FileManager.default.fileExists(atPath:configuration(profile).path) ? configuration(profile):nil,environmentGrants:FileManager.default.fileExists(atPath:grants(profile).path) ? grants(profile):nil)
                preparation=setup
                do {
                    while true {
                        try Task.checkCancellation()
                        let bytes=try setup.receive();if !bytes.isEmpty {output(bytes)}
                        let status=try setup.status()
                        if status.phase=="exited" {
                            // Drain the final output before replacing the session.
                            let tail=try setup.receive();if !tail.isEmpty {output(tail)}
                            guard status.exit_code==0 else {throw TramesError.message(L10n.text("Debian 软件安装失败（%@）。可打开维护终端修复，或重新打开以重试。", String(describing: status.exit_code ?? 255)))}
                            break
                        }
                        if ["failed","cancelled"].contains(status.phase) {throw TramesError.message(status.error ?? L10n.text("Debian 软件准备已停止"))}
                        try await Task.sleep(for:.milliseconds(50))
                    }
                } catch {setup.close();preparation=nil;throw error}
                setup.close();preparation=nil
                profile.needsSetup=false;try replace(profile)
            }
            try Task.checkCancellation();guard generation==began,!resetting else {throw CancellationError()}
            if vulkan,icd==nil {throw TramesError.message("Missing bundled Vulkan compute driver")}
            let retryUntil=Date().addingTimeInterval(10)
            diagnostics.report(InstallationProgress(stage:"boot",item:profile.bootTarget))
            #if TRAMES_ENABLE_ANDROID
            // TOML's Android boot target owns /init. The embedding's separate Linux
            // init selector remains "shell"; forwarding "android" rejects startup.
            let linuxInit=profile.bootTarget == "android" ? "shell" : profile.boot
            #else
            let linuxInit=profile.boot
            #endif
            SharedInboxBridge.drainSharedInbox()
            let sharedDir = try? SharedInboxBridge.sharedDirectory()
            while true {
                try Task.checkCancellation()
                let resolvedMounts = await mountStore.resolveForSession(environmentID: profile.id, sharedDirectory: sharedDir)
                failedMountIDsByEnvironment[profile.id] = Set(resolvedMounts.failedMountIDs)
                #if TRAMES_ENABLE_ANDROID
                let local=try LocalSession(store:active,rootfs:nil,total:UInt64(total),available:UInt64(available),network:"host",useVolumeBudget:useVolumeBudget,muslLibc:musl,bionicBundle:bionic,glibcBundle:glibc,pureAccelerator:true,vulkanICD:icd,memoryBudgetMiB:memoryBudgetMiB,processMemoryBudgetMiB:processMemoryBudgetMiB,multipleTerminals:profile.bootTarget == "linux",initiallyPaused:true,storeOwnerLock:lock,distribution:profile.distro,initMode:maintenance ? "shell" : linuxInit,target:profile.bootTarget,environmentConfig: !maintenance && FileManager.default.fileExists(atPath:configuration(profile).path) ? configuration(profile):nil,environmentGrants: !maintenance && FileManager.default.fileExists(atPath:grants(profile).path) ? grants(profile):nil,hostMounts:resolvedMounts.mounts,mountLease:resolvedMounts.lease)
                #else
                let local=try LocalSession(store:active,rootfs:nil,total:UInt64(total),available:UInt64(available),network:"host",useVolumeBudget:useVolumeBudget,muslLibc:musl,glibcBundle:glibc,pureAccelerator:true,vulkanICD:icd,memoryBudgetMiB:memoryBudgetMiB,processMemoryBudgetMiB:processMemoryBudgetMiB,multipleTerminals:true,initiallyPaused:true,storeOwnerLock:lock,distribution:profile.distro,initMode:maintenance ? "shell" : linuxInit,target:"linux",environmentConfig: !maintenance && FileManager.default.fileExists(atPath:configuration(profile).path) ? configuration(profile):nil,environmentGrants: !maintenance && FileManager.default.fileExists(atPath:grants(profile).path) ? grants(profile):nil,hostMounts:resolvedMounts.mounts,mountLease:resolvedMounts.lease)
                #endif
                do {
                    var status=try local.status()
                    while status.phase=="starting" {try await Task.sleep(for:.milliseconds(20));status=try local.status()}
                    if status.phase=="failed" {
                        if status.error?.contains("errno 16")==true,Date()<retryUntil {local.close();try await Task.sleep(for:.milliseconds(50));continue}
                        throw TramesError.message(status.error ?? L10n.text("Linux 环境启动失败"))
                    }
                    try Task.checkCancellation();diagnostics.finish();return local
                } catch {local.close();throw error}
            }
        } catch {diagnostics.finish(error:error);throw error}
    }
    func reset(profile:RootfsEnvironment? = nil) async throws {
        guard !resetting else {throw TramesError.message(L10n.text("Linux 环境正在重置"))}
        let availableProfiles=try profiles(),requested=profile?.id ?? availableProfiles.first?.id
        guard let profile=availableProfiles.first(where:{$0.id==requested}) else {throw RootfsCatalogError.noSuchItem}
        #if TRAMES_ENABLE_ANDROID
        let requiresSourceArchive=["custom","android"].contains(profile.distro)
        #else
        let requiresSourceArchive=profile.distro=="custom"
        #endif
        guard !requiresSourceArchive || FileManager.default.fileExists(atPath:source(profile).path) else {throw TramesError.message(L10n.text("请重新导入此自定义 rootfs"))}
        resetting=true;generation &+= 1;defer {resetting=false}
        try await LocalSession.reset(store:profile.storeURL(in:root),storeOwnerLock:ownerLock(profile))
        if profile.distro=="debian" {var next=profile;next.needsSetup=true;try replace(next)}
    }
    #if DEBUG
    func seedConfigurationUIFixtures() throws {
        guard try profiles().count==1 else{return}
        let values=[RootfsCatalog.alpine.environments[0],RootfsEnvironment(id:"e478757e-f5ab-40d9-aa62-d048b27da7a3",name:"Debian",store:"environments/debian",distribution:"debian"),RootfsEnvironment(id:"bd0a913b-9568-4da4-9a3b-9d44fa510154",name:"Android",store:"environments/android",distribution:"android",target:"android")]
        for profile in values.dropFirst() {try writeConfiguration(profile);try LocalSession.environmentConfig(["action":"grant","uuid":profile.id,"clipboard":true]).write(to:grants(profile),options:.atomic)}
        try RootfsCatalog(version:1,environments:values).save(root)
    }
    #endif

}
