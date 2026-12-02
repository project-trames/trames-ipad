// SPDX-License-Identifier: GPL-3.0-or-later
import XCTest
import TramesKit
@testable import Trames

@MainActor
final class EnvironmentAutosaveTests:XCTestCase {
    func testEditsAutosaveAndFlushKeepsTheLatestValues() async throws {
        let root=FileManager.default.temporaryDirectory.appendingPathComponent("autosave-\(UUID())")
        defer {try? FileManager.default.removeItem(at:root)}
        let store=try EnvironmentStore(storageRoot:root)
        let profile=try await store.create(name:"Auto",distribution:"alpine",initMode:"shell",packages:"minimal",archive:nil,sha256:nil)
        let editor=EnvironmentEditor()
        await editor.load(profile,store:store)
        editor.string("session.cwd").wrappedValue="/tmp/automatic"
        try await Task.sleep(for:.milliseconds(700))
        let automatic=try await store.configurationSnapshot(profile)
        XCTAssertEqual(automatic.document.string("session.cwd"),"/tmp/automatic")
        XCTAssertFalse(editor.dirty)
        editor.string("session.cwd").wrappedValue="/tmp/first"
        async let first=editor.flush()
        await Task.yield()
        editor.string("session.cwd").wrappedValue="/tmp/latest"
        editor.permissions["clipboard"]=false
        let flushed=await editor.flush()
        let initial=await first
        XCTAssertTrue(flushed);XCTAssertTrue(initial)
        let latest=try await store.configurationSnapshot(profile)
        XCTAssertEqual(latest.document.string("session.cwd"),"/tmp/latest")
        XCTAssertFalse(latest.permissions["clipboard"] ?? true)
        XCTAssertFalse(editor.dirty)
    }

    func testInvalidEditKeepsLastSavedConfigurationAndCanBeCorrected() async throws {
        let root=FileManager.default.temporaryDirectory.appendingPathComponent("autosave-invalid-\(UUID())")
        defer {try? FileManager.default.removeItem(at:root)}
        let store=try EnvironmentStore(storageRoot:root)
        let profile=try await store.create(name:"Auto",distribution:"alpine",initMode:"shell",packages:"minimal",archive:nil,sha256:nil)
        let editor=EnvironmentEditor()
        await editor.load(profile,store:store)
        let before=try await store.configurationSnapshot(profile)
        editor.document?.set("resources.cpus",.number(0))
        let invalid=await editor.flush()
        XCTAssertFalse(invalid);XCTAssertNotNil(editor.failure)
        let unchanged=try await store.configurationSnapshot(profile)
        XCTAssertEqual(unchanged,before)
        editor.document?.set("resources.cpus",.number(1))
        let corrected=await editor.flush()
        XCTAssertTrue(corrected);XCTAssertNil(editor.failure)
        let saved=try await store.configurationSnapshot(profile)
        XCTAssertEqual(saved.document.get("resources.cpus"),.number(1))
    }
}
