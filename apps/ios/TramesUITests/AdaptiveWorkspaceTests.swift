// SPDX-License-Identifier: GPL-3.0-or-later
import XCTest
import UIKit

final class AdaptiveWorkspaceTests: XCTestCase {
    func testWorkspaceKeepsTerminalAccessibleAcrossGeometryChanges() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["--ui-acceptance", "--keyboard-ui-acceptance",
                               "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        defer { XCUIDevice.shared.orientation = .portrait; app.terminate() }
        let terminal = app.descendants(matching: .any)["terminal-viewport"].firstMatch
        XCTAssertTrue(terminal.waitForExistence(timeout: 20), app.debugDescription)
        // Keep this test about window geometry and navigation. The separate
        // input-method test covers the system keyboard's presentation cycle.
        let systemKeyboard=app.buttons["toggle-system-keyboard"]
        if systemKeyboard.waitForExistence(timeout:5) {systemKeyboard.tap()}
        for orientation: UIDeviceOrientation in [.portrait, .landscapeLeft, .portrait] {
            XCUIDevice.shared.orientation = orientation
            let fits = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
                let frame = terminal.frame
                let bounds = app.frame
                let manager = app.buttons["open-manager"].frame
                return frame.width > 0 && frame.height > 0
                    && frame.minX >= bounds.minX - 1 && frame.maxX <= bounds.maxX + 1
                    && frame.minY >= bounds.minY - 1 && frame.maxY <= bounds.maxY + 1
                    && manager.minY >= bounds.minY - 1 && manager.maxY <= bounds.maxY + 1
            }, object: terminal)
            XCTAssertEqual(XCTWaiter.wait(for: [fits], timeout: 10), .completed, app.debugDescription)
            // Compact layouts intentionally hide metrics while typing.
            let state = app.staticTexts["session-state"]
            if state.exists { XCTAssertTrue(state.isHittable) }
            if app.buttons["compact-tab-switcher"].exists {
                app.buttons["compact-active-tab"].tap()
                let quick=app.buttons.matching(NSPredicate(format:"identifier BEGINSWITH %@","quick-switch-")).firstMatch
                XCTAssertTrue(quick.waitForExistence(timeout:5),app.debugDescription)
                XCTAssertFalse(app.buttons["compact-switcher-new"].exists)
                quick.tap()
                app.buttons["compact-tab-switcher"].tap()
                XCTAssertTrue(app.buttons["compact-switcher-new"].waitForExistence(timeout: 5))
                app.buttons["Done"].tap()
                XCTAssertTrue(terminal.waitForExistence(timeout: 5))
            }
            let screenshot = XCTAttachment(screenshot: app.screenshot())
            screenshot.name = "Adaptive workspace \(orientation.rawValue)"
            screenshot.lifetime = .keepAlways
            add(screenshot)
        }
    }

    func testAccessoryScrollsAndSystemKeyboardTogglesWithoutHidingKeys() {
        continueAfterFailure=false
        XCUIDevice.shared.orientation = .portrait
        let app=XCUIApplication()
        app.launchArguments=["--ui-acceptance","--keyboard-ui-acceptance"]
        app.launch()
        defer {app.terminate()}
        let terminal=app.descendants(matching:.any)["terminal-viewport"].firstMatch
        XCTAssertTrue(terminal.waitForExistence(timeout:20))
        terminal.tap()
        let scroll=app.scrollViews["terminal-accessory-scroll"]
        XCTAssertTrue(scroll.waitForExistence(timeout:5),app.debugDescription)
        scroll.swipeLeft()
        let expanded=app.buttons["terminal-extended-keyboard-toggle"]
        if !expanded.isHittable {scroll.swipeLeft()}
        XCTAssertTrue(expanded.isHittable,app.debugDescription)
        let hide=app.buttons["toggle-system-keyboard"]
        XCTAssertTrue(hide.isHittable)
        hide.tap()
        XCTAssertTrue(scroll.exists)
        XCTAssertTrue(hide.isHittable)
        hide.tap()
        XCTAssertTrue(scroll.exists)
        XCTAssertTrue(hide.isHittable)
        XCTAssertTrue(terminal.isHittable)
    }
}
