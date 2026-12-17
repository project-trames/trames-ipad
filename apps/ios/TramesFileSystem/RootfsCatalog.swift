// SPDX-License-Identifier: GPL-3.0-or-later
import Foundation
#if canImport(Darwin)
import Darwin
#endif

enum RootfsCatalogError: Error { case invalidStore, noSuchItem, unavailable }
struct RootfsEnvironment: Codable, Equatable, Identifiable, Sendable {
    let id: String
    let name: String
    let store: String
    var distribution: String? = nil
    var initMode: String? = nil
    var packages: String? = nil
    var needsSetup: Bool? = nil
    var sourceSHA256: String? = nil
    var target: String? = nil
    // Boot mode is an in-memory UI cache of the TOML profile. This JSON file
    // is an installation/File Provider index, never configuration authority.
    enum CodingKeys:String,CodingKey {case id,name,store,distribution,packages,needsSetup,sourceSHA256,target}
    var bootTarget: String { target ?? (distro == "android" ? "android" : "linux") }
    var distro: String { distribution ?? "alpine" }
    var boot: String { initMode ?? "shell" }
    func storeURL(in root:URL) throws -> URL {
        guard !id.isEmpty,id.utf8.count<=64,id.allSatisfy({$0.isASCII && ($0.isLetter || $0.isNumber || $0=="-")}),
              !name.isEmpty,name.utf8.count<=255,!name.contains("/"),!name.utf8.contains(0),
              !store.hasPrefix("/"),!store.split(separator:"/",omittingEmptySubsequences:false).contains(where:{$0.isEmpty || $0=="." || $0==".."}) else { throw RootfsCatalogError.invalidStore }
        let canonicalRoot=root.resolvingSymlinksInPath()
        let url=canonicalRoot.appendingPathComponent(store,isDirectory:true).resolvingSymlinksInPath()
        guard url.path.hasPrefix(canonicalRoot.path+"/") else { throw RootfsCatalogError.invalidStore }
        return url
    }
}
struct RootfsCatalog: Codable {
    let version: Int
    let environments: [RootfsEnvironment]
    static let alpine=RootfsCatalog(version:1,environments:[RootfsEnvironment(id:"alpine",name:"Alpine",store:"environment")])
    func installedEnvironments(in root:URL) throws -> [RootfsEnvironment] {
        try environments.filter {FileManager.default.fileExists(atPath:try $0.storeURL(in:root).appendingPathComponent("manifest").path)}
    }
    static func load(_ root:URL) throws -> RootfsCatalog {
        let data=try Data(contentsOf:root.appendingPathComponent("roots.json"))
        guard data.count<=65536 else { throw RootfsCatalogError.invalidStore }
        let result=try JSONDecoder().decode(Self.self,from:data)
        guard result.version==1,result.environments.count<=64,Set(result.environments.map(\.id)).count==result.environments.count,Set(result.environments.map(\.store)).count==result.environments.count else { throw RootfsCatalogError.invalidStore }
        for environment in result.environments { _=try environment.storeURL(in:root) }
        return result
    }
    func save(_ root:URL) throws {
        try JSONEncoder().encode(self).write(to:root.appendingPathComponent("roots.json"),options:.atomic)
    }
}
enum RootfsLocations {
    static var group: String? { Bundle.main.object(forInfoDictionaryKey:"TramesAppGroup") as? String }
    static var sharedRoot: URL? {
        guard let group else { return nil }
        return FileManager.default.containerURL(forSecurityApplicationGroupIdentifier:group)?.appendingPathComponent("Trames",isDirectory:true)
    }
    static func prepare(privateRoot:URL,sharedRoot:URL?) throws -> URL {
        guard let sharedRoot else { return privateRoot }
        let fm=FileManager.default
        let old=privateRoot.appendingPathComponent("environment",isDirectory:true)
        let shared=sharedRoot.appendingPathComponent("environment",isDirectory:true)
        do {
            try fm.createDirectory(at:sharedRoot,withIntermediateDirectories:true)
            // Never choose a second root silently if both stores contain data.
            if fm.fileExists(atPath:old.path) && fm.fileExists(atPath:shared.path) { return privateRoot }
            // Finish fallible catalog work before moving existing user data.
            if !fm.fileExists(atPath:sharedRoot.appendingPathComponent("roots.json").path) { try RootfsCatalog.alpine.save(sharedRoot) }
            if fm.fileExists(atPath:old.path) { try fm.moveItem(at:old,to:shared) }
        } catch {
            if fm.fileExists(atPath:old.path) || !fm.fileExists(atPath:shared.path) { return privateRoot }
            throw error
        }
        return sharedRoot
    }
}
struct RootfsEntry {
    let path: Data
    let inode: UInt64
    let kind: UInt8
    let mode: UInt32
    let modified: Date
    var filename: String { String(decoding:path.split(separator:47).last ?? Data.SubSequence(),as:UTF8.self) }
    var parent: Data { guard let index=path.lastIndex(of:47),index>0 else { return Data([47]) };return Data(path[..<index]) }
    func identifier(environment:String) -> String { "node/\(environment)/p/\(String(RootfsSnapshot.hash(path),radix:16))" }
}
/// Reads the atomic v3/v4/v5 checkpoint and complete incremental WAL frames without taking its writer lock.
/// No VFS instance is opened, no recovery runs and no namespace is modified.
struct RootfsSnapshot {
    let store: URL
    let revision: UInt64
    let entries: [Data:RootfsEntry]
    static func hash(_ data:Data) -> UInt64 { data.reduce(0xcbf29ce484222325) { ($0 ^ UInt64($1)) &* 0x100000001b3 } }
    init(store:URL) throws {
        let data=try Self.readImage(store)
        guard data.count>=48 else { throw RootfsCatalogError.invalidStore }
        var tail=Reader(data:Data(data.suffix(8)))
        let checksum=try tail.uint(8)
        let body=Data(data.dropLast(8));guard Self.hash(body)==checksum else { throw RootfsCatalogError.invalidStore }
        var r=Reader(data:body)
        guard try r.take(8)==Data("TRAMESFS".utf8) else { throw RootfsCatalogError.invalidStore }
        let version=try r.uint(4);guard (3...5).contains(version) else { throw RootfsCatalogError.invalidStore }
        let fileLimit=try r.uint(8),limit=try r.uint(4),next=try r.uint(8)
        let count=try r.uint(4),paths=try r.uint(4)
        if version==5 {_=try r.uint(8)}
        // The recorded quota is not an allocation size. Each inode has at
        // least 76 encoded bytes and each path needs at least 13.
        guard fileLimit>0,fileLimit<=Int64.max,limit>=3,count>0,count<=limit,paths<=limit,
              count<=(body.count-r.offset)/76,paths<=(body.count-r.offset)/13 else { throw RootfsCatalogError.invalidStore }
        struct Node { let inode:UInt64;let kind:UInt8;let mode:UInt32;let modified:Date }
        var nodes:[UInt64:Node]=[:]
        for _ in 0..<count {
            let inode=try r.uint(8),mode=UInt32(try r.uint(4));_=try r.take(8)
            let kind=try r.take(4);guard let tag=kind.first,tag<=8,kind.dropFirst().allSatisfy({$0==0}),inode>0,inode<next,nodes[inode]==nil else { throw RootfsCatalogError.invalidStore }
            _=try r.take(16);let seconds=Int64(bitPattern:try r.uint(8));let nanos=try r.uint(4);_=try r.take(20)
            guard nanos<1_000_000_000 else { throw RootfsCatalogError.invalidStore }
            let size=try r.uint(4);guard size<4096 else { throw RootfsCatalogError.invalidStore };_=try r.take(Int(size))
            nodes[inode]=Node(inode:inode,kind:tag,mode:mode,modified:Date(timeIntervalSince1970:Double(seconds)+Double(nanos)/1_000_000_000))
        }
        if version>=4 {
            let count=try r.uint(4);guard count<=nodes.count else { throw RootfsCatalogError.invalidStore }
            for _ in 0..<count {
                let inode=try r.uint(8),count=try r.uint(4);guard nodes[inode] != nil,count>0,count<=128 else { throw RootfsCatalogError.invalidStore }
                for _ in 0..<count { let name=try r.uint(4),value=try r.uint(4);guard name<=255,value<=65536 else { throw RootfsCatalogError.invalidStore };_=try r.take(Int(name+value)) }
            }
        }
        var entries:[Data:RootfsEntry]=[:]
        for _ in 0..<paths {
            let length=try r.uint(4),inode=try r.uint(8)
            guard length>0,length<4096,let node=nodes[inode] else { throw RootfsCatalogError.invalidStore }
            let path=try r.take(Int(length));let parts=path.dropFirst().split(separator:47,omittingEmptySubsequences:false)
            guard path.first==47,!path.contains(0),entries[path]==nil,path==Data([47]) || parts.allSatisfy({!$0.isEmpty && $0.count<=255 && $0 != Data(".".utf8) && $0 != Data("..".utf8)}) else { throw RootfsCatalogError.invalidStore }
            entries[path]=RootfsEntry(path:path,inode:inode,kind:node.kind,mode:node.mode,modified:node.modified)
        }
        guard r.offset==body.count,entries[Data([47])]?.kind==0 else { throw RootfsCatalogError.invalidStore }
        for entry in entries.values where entry.path != Data([47]) { guard entries[entry.parent]?.kind==0 else { throw RootfsCatalogError.invalidStore } }
        self.store=store;self.revision=checksum;self.entries=entries
    }
    static func signature(store:URL) throws -> String {
        try ["manifest","manifest.wal"].map { name in
            let path=store.appendingPathComponent(name).path
            if name == "manifest.wal", !FileManager.default.fileExists(atPath:path) {return "-"}
            let a=try FileManager.default.attributesOfItem(atPath:path)
            return "\(a[.systemFileNumber] ?? "")/\(a[.modificationDate] ?? "")/\(a[.size] ?? "")"
        }.joined(separator:"/")
    }
    private static func readImage(_ store:URL) throws -> Data {
        // A writer may replace the checkpoint between our two opens. Retry the
        // pair on a chain mismatch; no writer lock or recovery is acquired.
        for attempt in 0..<3 {
            do { return try readImageOnce(store) }
            catch { if attempt == 2 {throw error} }
        }
        throw RootfsCatalogError.invalidStore
    }
    private static func readImageOnce(_ store:URL) throws -> Data {
        var image=try Data(contentsOf:store.appendingPathComponent("manifest"))
        let url=store.appendingPathComponent("manifest.wal")
        guard FileManager.default.fileExists(atPath:url.path) else {return image}
        let wal=try Data(contentsOf:url)
        if wal.starts(with:Data("TRMWAL02".utf8)) {return try replayLogical(image,wal)}
        var r=Reader(data:wal),frames:[Data]=[]
        while wal.count-r.offset>=16 {
            guard try r.take(8)==Data("TRMWAL01".utf8) else {throw RootfsCatalogError.invalidStore}
            let length=try r.uint(8)
            guard length>=24,length<=Int.max else {throw RootfsCatalogError.invalidStore}
            if length+8>wal.count-r.offset {break}
            let body=try r.take(Int(length)),digest=try r.uint(8)
            guard Self.hash(body)==digest else {throw RootfsCatalogError.invalidStore}
            frames.append(body)
        }
        let current=Self.hash(image)
        var first=0
        for (i,body) in frames.enumerated() {
            var header=Reader(data:body);_=try header.uint(8)
            if try header.uint(8)==current {first=i+1}
        }
        if first==frames.count {return image}
        var spans=[JournalSpan(buffer:JournalBuffer(image),start:0,count:image.count)]
        var imageLength=image.count,expected=current
        for body in frames.dropFirst(first) {
            var d=Reader(data:body)
            guard try d.uint(8)==expected else {throw RootfsCatalogError.invalidStore}
            let target=try d.uint(8),length=try d.uint(8)
            guard length>=48,length<=Int.max else {throw RootfsCatalogError.invalidStore}
            var ends:[Int]=[],end=0
            for span in spans {end+=span.count;ends.append(end)}
            var next:[JournalSpan]=[],produced=0
            while d.offset<body.count {
                let tag=try d.uint(1)
                if tag==0 {
                    let start=try d.uint(8),count=try d.uint(8)
                    guard start<=imageLength,count>0,count<=imageLength-Int(start),count<=Int(length)-produced else {throw RootfsCatalogError.invalidStore}
                    produced+=Int(count)
                    var at=Int(start),remaining=Int(count),low=0,high=ends.count
                    while low<high {let mid=(low+high)/2;if ends[mid]<=at {low=mid+1}else{high=mid}}
                    var index=low
                    while remaining>0 {
                        let span=spans[index],base=index==0 ? 0:ends[index-1]
                        let offset=at-base,n=min(remaining,span.count-offset)
                        Self.appendSpan(&next,JournalSpan(buffer:span.buffer,start:span.start+offset,count:n))
                        at+=n;remaining-=n;index+=1
                    }
                } else if tag==1 {
                    let count=try d.uint(8)
                    guard count>0,count<=Int(length)-produced else {throw RootfsCatalogError.invalidStore}
                    let bytes=try d.take(Int(count))
                    Self.appendSpan(&next,JournalSpan(buffer:JournalBuffer(bytes),start:0,count:Int(count)))
                    produced+=Int(count)
                } else {throw RootfsCatalogError.invalidStore}
            }
            guard produced==Int(length) else {throw RootfsCatalogError.invalidStore}
            spans=next;imageLength=Int(length);expected=target
        }
        image=Self.flatten(spans)
        guard Self.hash(image)==expected else {throw RootfsCatalogError.invalidStore}
        return image
    }
    /// Opaque inode records preserve the Rust wire layout. Replay does not touch
    /// object files or acquire the writer lock; the final snapshot validates UI
    /// metadata and parent links through the ordinary parser above.
    private struct LogicalImage {
        var sequence:UInt64=0
        var next:UInt64
        var fileLimit:UInt64
        var nodeLimit:UInt64
        var nodes:[UInt64:Data]=[:]
        var attrs:[UInt64:Data]=[:]
        var paths:[Data:UInt64]=[:]
        var references:[UInt64:Int]=[:]
        static func invalid() -> RootfsCatalogError { .invalidStore }
        init(_ image:Data) throws {
            guard image.count>=48 else {throw Self.invalid()}
            let body=Data(image.dropLast(8));var tail=Reader(data:Data(image.suffix(8)))
            guard try RootfsSnapshot.hash(body)==tail.uint(8) else {throw Self.invalid()}
            var d=Reader(data:body)
            guard try d.take(8)==Data("TRAMESFS".utf8) else {throw Self.invalid()}
            let version=try d.uint(4);guard (3...5).contains(version) else {throw Self.invalid()}
            fileLimit=try d.uint(8);nodeLimit=try d.uint(4);next=try d.uint(8)
            let count=try d.uint(4),pathCount=try d.uint(4)
            guard fileLimit>0,fileLimit<=Int64.max,nodeLimit>=3,count>0,count<=nodeLimit,pathCount<=nodeLimit,
                  count<=(body.count-d.offset)/76,pathCount<=(body.count-d.offset)/13 else {throw Self.invalid()}
            if version==5 {sequence=try d.uint(8)}
            for _ in 0..<count {
                let inode=try d.uint(8),start=d.offset
                _=try d.take(64);_=try Self.counted(&d,limit:4095)
                guard inode>0,inode<next,nodes[inode]==nil else {throw Self.invalid()}
                nodes[inode]=Data(body[start..<d.offset])
            }
            if version>=4 {
                let count=try d.uint(4);guard count<=nodes.count else {throw Self.invalid()}
                for _ in 0..<count {
                    let inode=try d.uint(8)
                    guard nodes[inode] != nil,attrs[inode]==nil else {throw Self.invalid()}
                    attrs[inode]=try Self.attributes(&d)
                }
            }
            for _ in 0..<pathCount {
                let length=try d.uint(4),inode=try d.uint(8)
                guard length>0,length<4096,nodes[inode] != nil else {throw Self.invalid()}
                let path=try d.take(Int(length))
                guard paths.updateValue(inode,forKey:path)==nil else {throw Self.invalid()}
                references[inode,default:0]+=1
            }
            guard d.offset==body.count else {throw Self.invalid()}
        }
        static func counted(_ d:inout Reader,limit:UInt64) throws -> Data {
            let n=try d.uint(4);guard n<=limit else {throw invalid()};return try d.take(Int(n))
        }
        static func attributes(_ d:inout Reader) throws -> Data {
            let start=d.offset,count=try d.uint(4);guard count<=128 else {throw invalid()}
            var total:UInt64=0,names=Set<Data>()
            for _ in 0..<count {
                let n=try d.uint(4),v=try d.uint(4);total+=n+v
                guard n<=255,v<=65536,total<=65536 else {throw invalid()}
                guard names.insert(try d.take(Int(n))).inserted else {throw invalid()}
                _=try d.take(Int(v))
            }
            return Data(d.data[start..<d.offset])
        }
        mutating func path(_ key:Data,_ inode:UInt64?,touched:inout Set<UInt64>) throws {
            guard !key.isEmpty,key.count<4096,key.first==47,!key.contains(0) else {throw Self.invalid()}
            if let old=paths.removeValue(forKey:key) {references[old,default:0]-=1;touched.insert(old)}
            if let inode {
                guard nodes[inode] != nil else {throw Self.invalid()}
                paths[key]=inode;references[inode,default:0]+=1;touched.insert(inode)
            }
        }
        mutating func apply(_ body:Data,_ sequence:UInt64) throws {
            var d=Reader(data:body);let next=try d.uint(8),fileLimit=try d.uint(8),nodeLimit=try d.uint(4),count=try d.uint(4)
            guard fileLimit>0,fileLimit<=Int64.max,nodeLimit>=3,count<=body.count-d.offset else {throw Self.invalid()}
            var touched=Set<UInt64>()
            for _ in 0..<count {
                switch try d.uint(1) {
                case 1:
                    let inode=try d.uint(8),start=d.offset;_=try d.take(64);_=try Self.counted(&d,limit:4095)
                    guard inode>0,inode<next else {throw Self.invalid()}
                    nodes[inode]=Data(body[start..<d.offset]);attrs[inode]=try Self.attributes(&d);touched.insert(inode)
                case 2:
                    let key=try Self.counted(&d,limit:4095),inode=try d.uint(8)
                    try path(key,inode==0 ? nil:inode,touched:&touched)
                case 3:
                    let from=try Self.counted(&d,limit:4095),to=try Self.counted(&d,limit:4095),exchange=try d.uint(1)
                    guard exchange<=1,from != Data([47]),to != Data([47]),paths[from] != nil,exchange==0 || paths[to] != nil else {throw Self.invalid()}
                    var moves:[(Data,Data,UInt64)]=[]
                    for (a,b) in exchange==1 ? [(from,to),(to,from)]:[(from,to)] {
                        guard let inode=paths[a],let node=nodes[inode] else {throw Self.invalid()}
                        moves.append((a,b,inode))
                        if node[12]==0 {
                            let prefix=a+Data([47])
                            for (key,inode) in paths where key.starts(with:prefix) {
                                moves.append((key,b+key.dropFirst(a.count),inode))
                            }
                        }
                    }
                    for (a,_,_) in moves {try path(a,nil,touched:&touched)}
                    for (_,b,inode) in moves {try path(b,inode,touched:&touched)}
                default:throw Self.invalid()
                }
            }
            guard d.offset==body.count else {throw Self.invalid()}
            for inode in touched where references[inode,default:0]==0 {nodes.removeValue(forKey:inode);attrs.removeValue(forKey:inode);references.removeValue(forKey:inode)}
            self.next=next;self.fileLimit=fileLimit;self.nodeLimit=nodeLimit;self.sequence=sequence
        }
        static func uint(_ out:inout Data,_ value:UInt64,_ size:Int=8) {for i in 0..<size {out.append(UInt8(truncatingIfNeeded:value >> (i*8)))}}
        func encode() throws -> Data {
            let live=references.keys.filter {references[$0,default:0]>0}.sorted()
            guard !live.isEmpty,live.count<=nodeLimit,paths.count<=nodeLimit else {throw Self.invalid()}
            var out=Data("TRAMESFS".utf8);Self.uint(&out,5,4);Self.uint(&out,fileLimit);Self.uint(&out,nodeLimit,4);Self.uint(&out,next)
            Self.uint(&out,UInt64(live.count),4);Self.uint(&out,UInt64(paths.count),4);Self.uint(&out,sequence)
            for inode in live {guard let node=nodes[inode] else {throw Self.invalid()};Self.uint(&out,inode);out.append(node)}
            let attributed=live.filter {attrs[$0].map({$0 != Data(repeating:0,count:4)}) ?? false}
            Self.uint(&out,UInt64(attributed.count),4)
            for inode in attributed {Self.uint(&out,inode);out.append(attrs[inode]!)}
            for path in paths.keys.sorted(by:{$0.lexicographicallyPrecedes($1)}) {Self.uint(&out,UInt64(path.count),4);Self.uint(&out,paths[path]!);out.append(path)}
            guard out.count<=Int.max-8 else {throw Self.invalid()}
            Self.uint(&out,RootfsSnapshot.hash(out));return out
        }
    }
    private static func replayLogical(_ image:Data,_ wal:Data) throws -> Data {
        var image=try LogicalImage(image),r=Reader(data:wal),previous:UInt64?=nil
        while wal.count-r.offset>=24 {
            guard try r.take(8)==Data("TRMWAL02".utf8) else {throw RootfsCatalogError.invalidStore}
            let start=r.offset,sequence=try r.uint(8),length=try r.uint(8)
            guard sequence>0,previous==nil || previous!<UInt64.max && previous!+1==sequence,length>=24,length<=Int.max else {throw RootfsCatalogError.invalidStore}
            if length+8>wal.count-r.offset {break}
            let body=try r.take(Int(length)),end=r.offset,digest=try r.uint(8)
            guard Self.hash(Data(wal[start..<end]))==digest else {throw RootfsCatalogError.invalidStore}
            if sequence>image.sequence {
                guard image.sequence<UInt64.max,image.sequence+1==sequence else {throw RootfsCatalogError.invalidStore}
                try image.apply(body,sequence)
            }
            previous=sequence
        }
        return try image.encode()
    }

    private final class JournalBuffer {
        let data:Data
        init(_ data:Data) {self.data=data}
    }
    private struct JournalSpan {
        let buffer:JournalBuffer
        let start:Int
        var count:Int
    }
    private static func flatten(_ spans:[JournalSpan]) -> Data {
        var data=Data();data.reserveCapacity(spans.reduce(0){$0+$1.count})
        for span in spans {data.append(span.buffer.data[span.start..<span.start+span.count])}
        return data
    }
    private static func appendSpan(_ spans:inout [JournalSpan],_ span:JournalSpan) {
        if let last=spans.last,last.buffer===span.buffer,last.start+last.count==span.start {
            spans[spans.count-1].count+=span.count
        } else {spans.append(span)}
        if spans.count>=32768 {
            let bytes=Self.flatten(spans)
            spans=[JournalSpan(buffer:JournalBuffer(bytes),start:0,count:bytes.count)]
        }
    }
    func object(_ entry:RootfsEntry) throws -> URL {
        guard entry.kind==1 else { throw RootfsCatalogError.noSuchItem }
        return store.appendingPathComponent("objects",isDirectory:true).appendingPathComponent(String(format:"%016llx.dat",entry.inode))
    }
    @discardableResult
    func materialize(_ entry:RootfsEntry,to destination:URL) throws -> RootfsFileVersion {
        let result=try RootfsEditStore.copy(object(entry),to:destination)
        return RootfsFileVersion(inode:entry.inode,sha256:result.sha256)
    }
    private struct Reader {
        let data:Data;var offset=0
        mutating func take(_ count:Int) throws -> Data {
            guard count>=0,offset<=data.count,count<=data.count-offset else { throw RootfsCatalogError.invalidStore }
            defer { offset+=count };return Data(data[offset..<offset+count])
        }
        mutating func uint(_ count:Int) throws -> UInt64 {
            try take(count).enumerated().reduce(0) { $0 | UInt64($1.element) << ($1.offset*8) }
        }
    }
}
