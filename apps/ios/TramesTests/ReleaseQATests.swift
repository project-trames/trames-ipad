// SPDX-License-Identifier: GPL-3.0-or-later
import XCTest
import UIKit
import CryptoKit
import TramesKit
@testable import Trames

/// Only selected by the manual release runner. Normal test runs skip this actor.
@MainActor
final class ReleaseQATests: XCTestCase {
    func testReleaseMatrix() async throws {
        guard let encoded = ProcessInfo.processInfo.environment["TRAMES_RELEASE_QA"] else {
            throw XCTSkip("Manual release matrix was not requested")
        }
        let requests = try XCTUnwrap(JSONSerialization.jsonObject(with: try XCTUnwrap(Data(base64Encoded: encoded))) as? [[String:Any]])
        let raw = try XCTUnwrap(ProcessInfo.processInfo.environment["TRAMES_RELEASE_QA_ROOTFS"])
        let documents = FileManager.default.urls(for:.documentDirectory,in:.userDomainMask)[0]
        let archive = URL(fileURLWithPath:raw.replacingOccurrences(of:"{documents}",with:documents.path).replacingOccurrences(of:"{bundle}",with:Bundle.main.bundlePath))
        guard FileManager.default.fileExists(atPath:archive.path) else { throw TramesError.message("Pinned offline release rootfs is missing") }
        let scratch = FileManager.default.temporaryDirectory.appendingPathComponent("release-qa-"+UUID().uuidString)
        try FileManager.default.createDirectory(at:scratch,withIntermediateDirectories:true)
        let store = scratch.appendingPathComponent("store")
        // close() requests shutdown. Wait for the storage owner before removing
        // its directory, including when a workload throws midway through.
        let failure: Error?
        do {
            try await runMatrix(requests, archive:archive, scratch:scratch, store:store)
            failure = nil
        } catch {
            failure = error
        }
        try await LocalSession.reset(store:store)
        try FileManager.default.removeItem(at:scratch)
        if let failure { throw failure }
    }

    private func runMatrix(_ requests:[[String:Any]], archive:URL, scratch:URL, store:URL) async throws {
        let session = try LocalSession(store:store,rootfs:archive,total:8<<30,available:8<<30,
            network:"loopback",muslLibc:try EnvironmentStore.muslLibrary(),pureAccelerator:true,
            memoryBudgetMiB:2048,processMemoryBudgetMiB:1024,multipleTerminals:true,
            distribution:ProcessInfo.processInfo.environment["TRAMES_RELEASE_QA_DISTRO"] ?? "alpine")
        defer { session.close() }
        let previous = UIApplication.shared.connectedScenes.compactMap{$0 as? UIWindowScene}.flatMap(\.windows).first{$0.isKeyWindow}
        let window = UIWindow(windowScene:try XCTUnwrap(previous?.windowScene))
        let controller = UIViewController(), canvas = try WaylandCanvas()
        controller.view.backgroundColor = .black
        canvas.frame = CGRect(x:0,y:0,width:900,height:650);canvas.session=session
        canvas.sendInput={try? session.waylandCommand($0)}
        var renderError:String?
        canvas.onError={renderError=$0}
        controller.view.addSubview(canvas);window.rootViewController=controller;window.makeKeyAndVisible()
        defer {window.isHidden=true;previous?.makeKeyAndVisible()}
        var results:[[String:Any]]=[]
        var transcript=""
        func pump() throws {
            transcript += String(decoding:try session.receive(),as:UTF8.self)
            if transcript.utf8.count > 8<<20 {throw TramesError.message("Release test transcript exceeded 8 MiB")}
            if let renderError {throw TramesError.message(renderError)}
        }
        func send(_ text:String) async throws {
            let bytes=Data(text.utf8);var sent=0
            while sent<bytes.count {
                sent += try session.send(Data(bytes.dropFirst(sent).prefix(4096)))
                try pump();try await Task.sleep(for:.milliseconds(20))
            }
        }
        let began=Date()
        while try session.status().phase == "starting" {
            guard Date().timeIntervalSince(began)<60 else {throw TramesError.message("Release fixture boot timeout")}
            try await Task.sleep(for:.milliseconds(50))
        }
        try await send("stty -echo\n")
        let encodedAgent = try XCTUnwrap(ProcessInfo.processInfo.environment["TRAMES_RELEASE_QA_AGENT"])
        let agent = try XCTUnwrap(Data(base64Encoded: encodedAgent))
        let localSource = scratch.appendingPathComponent("agent.py")
        try agent.write(to: localSource)
        for request in requests {
            let id=try XCTUnwrap(request["id"] as? String), token=try XCTUnwrap(request["token"] as? String)
            let localRequest=scratch.appendingPathComponent("request.json")
            try JSONSerialization.data(withJSONObject:request).write(to:localRequest)
            let guest="/tmp/trames-release-"+token
            try session.transfer(guest:guest+".py",host:localSource,export:false)
            try session.transfer(guest:guest+".json",host:localRequest,export:false)
            var text="", captured:Data?, ready=false, result:[String:Any]?
            let capture=WaylandPixelCapture()
            var nextPixel=Date.distantPast
            if request["driver"] as? String == "firefox" {
                canvas.enablePixelInspection()
                // Debug acceptance only, at most one GPU readback per second.
                canvas.inspectFrame={texture,command in
                    if Date()>=nextPixel {nextPixel=Date().addingTimeInterval(1);capture.encode(texture,command)}
                }
            }
            defer {canvas.inspectFrame=nil}
            // With echo disabled, the shell prompt and the first protocol
            // record would otherwise share a line. PTYs can also split a
            // record across several reads, including between CR and LF.
            transcript.removeAll(keepingCapacity:true)
            try await send("printf '\\n'; python3 \(guest).py \(guest).json; rm -f \(guest).py \(guest).json\n")
            let deadline=Date().addingTimeInterval((request["timeout"] as? Double ?? 180)+90)
            while result==nil && Date()<deadline {
                try pump();text=transcript
                let lines=text.components(separatedBy:.newlines).dropLast()
                if !ready && lines.contains(where:{$0.hasPrefix("TRAMES_QA_READY:")}) {
                    let first=try XCTUnwrap(lines.first{$0.hasPrefix("TRAMES_QA_READY:")})
                    let payload=try JSONSerialization.jsonObject(with:Data(first.dropFirst("TRAMES_QA_READY:".count).utf8)) as? [String:Any]
                    guard payload?["token"] as? String==token else {throw TramesError.message("Wrong Firefox readiness token")}
                    let until=Date().addingTimeInterval(3)
                    while capture.bytes==nil && Date()<until {try await Task.sleep(for:.milliseconds(50));try pump()}
                    captured=try? capture.png();canvas.inspectFrame=nil;ready=true
                    try await send("CAPTURED:\(token)\n")
                }
                if let line=lines.first(where:{$0.hasPrefix("TRAMES_QA_RESULT:")}) {
                    result=try JSONSerialization.jsonObject(with:Data(line.dropFirst("TRAMES_QA_RESULT:".count).utf8)) as? [String:Any]
                }
                try await Task.sleep(for:.milliseconds(50))
            }
            var row=result ?? ["id":id,"token":token,"status":"timed_out","reason":"App session actor deadline"]
            if let captured {row["native_png"]=captured.base64EncodedString()}
            results.append(row)
            let log=XCTAttachment(string:text);log.name="release-qa-"+id;log.lifetime = .keepAlways;add(log)
            if result==nil {
                for pending in requests.dropFirst(results.count) {
                    results.append(["id":pending["id"] ?? "unknown","token":pending["token"] ?? "unknown","status":"blocked","reason":"Earlier app transport timed out"])
                }
                break
            }
        }
        let report:[String:Any] = ["release_qa_protocol":1,"cases":results,"metadata":["bundle":Bundle.main.bundleIdentifier ?? "unknown","product_version":Bundle.main.infoDictionary?["CFBundleShortVersionString"] ?? "unknown","model":UIDevice.current.model,"fixture":archive.lastPathComponent,"transport":"real iPad app LocalSession and native Metal presentation"]]
        let attachment=XCTAttachment(data:try JSONSerialization.data(withJSONObject:report),uniformTypeIdentifier:"public.json")
        attachment.name="release-qa-results.json";attachment.lifetime = .keepAlways;add(attachment)
        // Workload failure is carried by the strict host verifier; XCTest must
        // still export the receipt and failure attachments for a failed browser.
        XCTAssertEqual(results.count,requests.count,"The matrix did not produce every case receipt")
    }
}
