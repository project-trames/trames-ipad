// SPDX-License-Identifier: GPL-3.0-or-later
import XCTest
import UIKit
final class LaunchTests: XCTestCase {
    override func setUpWithError() throws { continueAfterFailure = false }
    // SwiftTerm's indefinite cursor animation makes XCTest wait 60 seconds
    // per action. Use the existing DEBUG steady-cursor mode for every launch;
    // window gestures and UIKit animations remain enabled.
    private func launchApp(_ arguments: [String] = []) -> XCUIApplication {
        let app = XCUIApplication()
        // Keep existing Chinese assertions independent of the CI machine's language.
        let language = arguments.contains("-AppleLanguages") ? [] : ["-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN"]
        app.launchArguments = ["--ui-acceptance"] + language + arguments
        app.launch()
        return app
    }
    private func checkLanguage(_ language:String, actions:String, manager:String, generalSettings:String, appearance:String, done:String) {
        let app=launchApp(["--workspace-ui-acceptance", "-AppleLanguages", "(\(language))", "-AppleLocale", language == "en" ? "en_US" : "zh_CN"])
        defer {app.terminate()}
        let menu=app.buttons["session-actions"]
        XCTAssertTrue(menu.waitForExistence(timeout:20),app.debugDescription)
        XCTAssertEqual(menu.label,actions)
        let openManager=app.buttons["open-manager"]
        XCTAssertTrue(openManager.waitForExistence(timeout:5),app.debugDescription)
        XCTAssertEqual(openManager.label,manager)
        openManager.tap()
        let settingsRow=app.descendants(matching:.any)["manager-row-settings"].firstMatch
        XCTAssertTrue(settingsRow.waitForExistence(timeout:8),app.debugDescription)
        settingsRow.tap()
        XCTAssertTrue(app.staticTexts[appearance].waitForExistence(timeout:5),app.debugDescription)
        XCTAssertTrue(app.buttons[done].exists)
        XCTAssertFalse(app.staticTexts[language == "en" ? "本地内存" : "Local Memory"].exists)
    }
    func testEnglishApplicationLanguage() {
        checkLanguage("en",actions:"New",manager:"Environments & Settings",generalSettings:"General Settings",appearance:"Appearance",done:"Done")
    }
    func testChineseApplicationLanguage() {
        checkLanguage("zh-Hans",actions:"新建",manager:"环境与设置",generalSettings:"通用设置",appearance:"外观",done:"完成")
    }
    func testWorkspaceTabsDetachDockAndTerminalTitleRemainsVisible() {
        let app=launchApp(["--workspace-ui-acceptance", "--tap-for-keyboard"])
        func element(_ prefix:String)->XCUIElement {
            app.descendants(matching:.any).matching(NSPredicate(format:"identifier BEGINSWITH %@",prefix)).firstMatch
        }
        let alpine=element("tab-terminal-"),title=element("window-title-wayland-")
        XCTAssertTrue(alpine.waitForExistence(timeout:20),app.debugDescription)
        XCTAssertTrue(title.waitForExistence(timeout:10),app.debugDescription)
        title.coordinate(withNormalizedOffset:CGVector(dx:0.25,dy:0.5)).press(forDuration:0.15,thenDragTo:alpine.coordinate(withNormalizedOffset:CGVector(dx:0.5,dy:0.5)))
        // Reaching the top edge never docks a floating window.
        XCTAssertTrue(title.exists,app.debugDescription)
        XCTAssertFalse(element("tab-wayland-").exists)
        let firstDock=element("dock-wayland-")
        XCTAssertEqual(firstDock.frame.width,44,accuracy:1);XCTAssertEqual(firstDock.frame.height,44,accuracy:1)
        firstDock.coordinate(withNormalizedOffset:CGVector(dx:0.1,dy:0.1)).tap()
        let graphic=element("tab-wayland-")
        XCTAssertTrue(graphic.waitForExistence(timeout:5),app.debugDescription)
        XCTAssertEqual(graphic.frame.midY,alpine.frame.midY,accuracy:5)
        alpine.tap();XCTAssertTrue(alpine.label.contains("Alpine"))
        graphic.coordinate(withNormalizedOffset:CGVector(dx:0.5,dy:0.5)).press(forDuration:0.15,thenDragTo:app.coordinate(withNormalizedOffset:CGVector(dx:0.55,dy:0.5)))
        XCTAssertTrue(title.waitForExistence(timeout:5),app.debugDescription)
        let resize=element("window-resize-wayland-")
        XCTAssertTrue(resize.waitForExistence(timeout:5))
        let oldRight=resize.frame.maxX,oldBottom=resize.frame.maxY
        let corner=resize.coordinate(withNormalizedOffset:CGVector(dx:0.85,dy:0.85))
        corner.press(forDuration:0.15,thenDragTo:corner.withOffset(CGVector(dx:-70,dy:-60)))
        XCTAssertLessThan(resize.frame.maxX,oldRight-40)
        XCTAssertLessThan(resize.frame.maxY,oldBottom-30)
        let minimize=element("minimize-wayland-")
        XCTAssertEqual(minimize.frame.width,44,accuracy:1);XCTAssertEqual(minimize.frame.height,44,accuracy:1)
        minimize.coordinate(withNormalizedOffset:CGVector(dx:0.1,dy:0.1)).tap()
        XCTAssertTrue(graphic.waitForExistence(timeout:5),app.debugDescription)
        XCTAssertTrue(alpine.isHittable)
        XCTAssertEqual(graphic.frame.midY,alpine.frame.midY,accuracy:5)
        graphic.tap()
        XCTAssertFalse(element("window-title-wayland-").exists)
        XCTAssertFalse(element("minimize-wayland-").exists)
        graphic.coordinate(withNormalizedOffset:CGVector(dx:0.5,dy:0.5)).press(forDuration:0.15,thenDragTo:app.coordinate(withNormalizedOffset:CGVector(dx:0.55,dy:0.5)))
        XCTAssertTrue(title.waitForExistence(timeout:5))
        let dock=element("dock-wayland-");dock.tap();XCTAssertTrue(graphic.waitForExistence(timeout:5))
        alpine.tap();XCTAssertTrue(alpine.label.contains("Alpine"))
        alpine.coordinate(withNormalizedOffset:CGVector(dx:0.5,dy:0.5)).press(forDuration:0.15,thenDragTo:app.coordinate(withNormalizedOffset:CGVector(dx:0.3,dy:0.6)))
        let terminalTitle=element("window-title-terminal-")
        XCTAssertTrue(terminalTitle.waitForExistence(timeout:5),app.debugDescription)
        element("dock-terminal-").tap();XCTAssertTrue(alpine.waitForExistence(timeout:5))
        XCTAssertTrue(alpine.label.contains("Alpine"));XCTAssertEqual(graphic.frame.midY,alpine.frame.midY,accuracy:5)
        let close=element("close-tab-terminal-")
        XCTAssertEqual(close.frame.width,44,accuracy:1);XCTAssertEqual(close.frame.height,44,accuracy:1)
        XCTAssertEqual(close.frame.minX,alpine.frame.maxX,accuracy:2)
        XCTAssertEqual(close.frame.midY,alpine.frame.midY,accuracy:2)
    }
    func testExtendedKeyboardRoundTripKeepsStatusVisibleAndLeavesResizeCorner() {
        let app=launchApp(["--keyboard-ui-acceptance"])
        let status=app.staticTexts["session-state"]
        XCTAssertTrue(status.waitForExistence(timeout:20),app.debugDescription)
        let viewport=app.descendants(matching:.any).matching(identifier:"terminal-viewport").firstMatch
        viewport.tap()
        func checkStatusAndCorner() {
            let toggle=app.buttons["terminal-extended-keyboard-toggle"]
            XCTAssertTrue(toggle.waitForExistence(timeout:5),app.debugDescription)
            // UIKit can finish keyboard layout after the toggle appears.
            // App.frame is window-local in iPad windowing; concrete controls
            // share screen coordinates, including the window's screen offset.
            let visible=XCTNSPredicateExpectation(predicate:NSPredicate { _,_ in
                status.isHittable && status.frame.maxY <= toggle.frame.minY+2 && toggle.frame.maxX <= viewport.frame.maxX-44
            },object:status)
            XCTAssertEqual(XCTWaiter.wait(for:[visible],timeout:5),.completed)
            XCTAssertTrue(status.exists);XCTAssertTrue(status.isHittable)
            XCTAssertGreaterThan(status.frame.height,0)
            XCTAssertLessThanOrEqual(status.frame.maxY,toggle.frame.minY+2)
            XCTAssertLessThanOrEqual(toggle.frame.maxX,viewport.frame.maxX-44)
        }
        checkStatusAndCorner()
        for _ in 0..<3 {
            app.buttons["terminal-extended-keyboard-toggle"].tap()
            let panel=app.descendants(matching:.any).matching(identifier:"terminal-extended-keyboard").firstMatch
            XCTAssertTrue(panel.waitForExistence(timeout:5),app.debugDescription)
            checkStatusAndCorner()
            app.buttons["terminal-extended-keyboard-toggle"].tap()
            let gone=XCTNSPredicateExpectation(predicate:NSPredicate(format:"exists == false"),object:panel)
            XCTAssertEqual(XCTWaiter.wait(for:[gone],timeout:5),.completed)
            checkStatusAndCorner()
        }
    }
    func testGraphicWindowPositionSurvivesAppBackground() {
        let app=launchApp(["--workspace-ui-acceptance"])
        let title=app.descendants(matching:.any).matching(NSPredicate(format:"identifier BEGINSWITH %@","window-title-wayland-")).firstMatch
        XCTAssertTrue(title.waitForExistence(timeout:20),app.debugDescription)
        let point=title.coordinate(withNormalizedOffset:CGVector(dx:0.2,dy:0.5))
        point.press(forDuration:0.15,thenDragTo:point.withOffset(CGVector(dx:110,dy:110)))
        let saved=title.frame
        for _ in 0..<2 {
            XCUIDevice.shared.press(.home)
            XCTAssertTrue(app.wait(for:.runningBackground,timeout:10))
            app.activate()
            XCTAssertTrue(title.waitForExistence(timeout:10),app.debugDescription)
            XCTAssertEqual(title.frame.minX,saved.minX,accuracy:2)
            XCTAssertEqual(title.frame.minY,saved.minY,accuracy:2)
            XCTAssertEqual(title.frame.width,saved.width,accuracy:2)
        }
    }
    func testOnlyAlpineCanMinimizeRestoreAndUseTheInvisibleResizeCorner() {
        XCUIDevice.shared.orientation = .portrait
        let app=launchApp(["--tap-for-keyboard"])
        func element(_ prefix:String)->XCUIElement {
            app.descendants(matching:.any).matching(NSPredicate(format:"identifier BEGINSWITH %@",prefix)).firstMatch
        }
        let state=app.staticTexts["session-state"]
        let ready=XCTNSPredicateExpectation(predicate:NSPredicate(format:"label == %@","Alpine"),object:state)
        XCTAssertEqual(XCTWaiter.wait(for:[ready],timeout:120),.completed)
        XCTAssertTrue(app.staticTexts["cpu-usage"].waitForExistence(timeout:6))
        XCTAssertTrue(app.staticTexts["memory-usage"].waitForExistence(timeout:6))
        XCTAssertTrue(app.staticTexts["disk-usage"].waitForExistence(timeout:6))
        for iteration in 0..<3 {
            let tab=element("tab-terminal-")
            let viewport=app.descendants(matching:.any).matching(identifier:"terminal-viewport").firstMatch
            tab.coordinate(withNormalizedOffset:CGVector(dx:0.5,dy:0.5)).press(forDuration:0.15,
                thenDragTo:viewport.coordinate(withNormalizedOffset:CGVector(dx:0.3,dy:0.6)))
            let title=element("window-title-terminal-")
            XCTAssertTrue(title.waitForExistence(timeout:5),app.debugDescription)
            if iteration==0 {
                let corner=element("window-resize-terminal-")
                XCTAssertTrue(corner.waitForExistence(timeout:5))
                XCTAssertFalse(app.images.matching(NSPredicate(format:"identifier BEGINSWITH %@","window-resize-")).firstMatch.exists)
                let viewport=app.descendants(matching:.any).matching(identifier:"terminal-viewport").firstMatch
                XCTAssertGreaterThan(viewport.frame.height,0)
                let oldRight=corner.frame.maxX
                let point=corner.coordinate(withNormalizedOffset:CGVector(dx:0.85,dy:0.85))
                point.press(forDuration:0.15,thenDragTo:point.withOffset(CGVector(dx:-60,dy:-40)))
                let resized=XCTNSPredicateExpectation(predicate:NSPredicate { _,_ in corner.frame.maxX < oldRight-30 },object:corner)
                XCTAssertEqual(XCTWaiter.wait(for:[resized],timeout:5),.completed)
                XCTAssertLessThan(corner.frame.maxX,oldRight-30)
            }
            element("minimize-terminal-").tap()
            XCTAssertTrue(tab.waitForExistence(timeout:5),app.debugDescription)
            let hidden=XCTNSPredicateExpectation(predicate:NSPredicate(format:"exists == false"),object:title)
            XCTAssertEqual(XCTWaiter.wait(for:[hidden],timeout:5),.completed)
            app.buttons["open-manager"].coordinate(withNormalizedOffset:CGVector(dx:0.5,dy:0.5)).tap()
            XCTAssertTrue(app.buttons["完成"].waitForExistence(timeout:10),app.debugDescription)
            app.buttons["完成"].tap()
            tab.tap()
            XCTAssertTrue(state.waitForExistence(timeout:5),app.debugDescription)
        }
        app.descendants(matching:.any).matching(identifier:"terminal-viewport").firstMatch.tap()
        app.typeText("exit\n")
        let exited=XCTNSPredicateExpectation(predicate:NSPredicate(format:"label BEGINSWITH %@","已退出"),object:state)
        XCTAssertEqual(XCTWaiter.wait(for:[exited],timeout:30),.completed)
    }
    func testSessionMenuContainsOnlyProductFeatures() {
        let app=launchApp(["--workspace-ui-acceptance"])
        XCTAssertTrue(app.buttons["open-manager"].waitForExistence(timeout:20))
        let newTerminal=app.buttons["session-actions"]
        XCTAssertTrue(newTerminal.waitForExistence(timeout:20))
        XCTAssertEqual(newTerminal.label,"新建")
        newTerminal.coordinate(withNormalizedOffset:CGVector(dx:0.5,dy:0.5)).tap()
        for identifier in ["new-terminal-action", "new-browser-action"] {
            XCTAssertTrue(app.descendants(matching:.any).matching(identifier:identifier).firstMatch.waitForExistence(timeout:5))
        }
        XCTAssertFalse(app.buttons["原生 CoreMark"].exists)
        XCTAssertFalse(app.buttons["SSH 连接"].exists);XCTAssertFalse(app.buttons["Files / SFTP"].exists)
    }
    func testGuestNativeManagerRequestReachesTheVisibleHostManager() {
        let app=launchApp()
        let ready=XCTNSPredicateExpectation(predicate:NSPredicate(format:"label == %@","Alpine"),object:app.staticTexts["session-state"])
        XCTAssertEqual(XCTWaiter.wait(for:[ready],timeout:120),.completed)
        // Exercise the actual running VM/PTY, rather than only the no-VM
        // workspace gesture fixture, then execute a command through that PTY.
        let terminalTab=app.descendants(matching:.any).matching(NSPredicate(format:"identifier BEGINSWITH %@","tab-terminal-")).firstMatch
        for _ in 0..<2 {
            // The keyboard can cover the lower half of App.frame. Drop in the
            // visible workspace rather than sending the tab into the keyboard.
            let viewport=app.descendants(matching:.any).matching(identifier:"terminal-viewport").firstMatch
            terminalTab.coordinate(withNormalizedOffset:CGVector(dx:0.5,dy:0.5)).press(forDuration:0.15,
                thenDragTo:viewport.coordinate(withNormalizedOffset:CGVector(dx:0.3,dy:0.6)))
            let dock=app.buttons.matching(NSPredicate(format:"identifier BEGINSWITH %@","dock-terminal-")).firstMatch
            XCTAssertTrue(dock.waitForExistence(timeout:5),app.debugDescription)
            dock.tap()
            XCTAssertTrue(terminalTab.waitForExistence(timeout:5))
        }
        // Native access follows the environment policy and OS grants. The
        // retired app-global allow/deny dialog is not part of this product.
        for _ in 0..<2 {
            app.descendants(matching:.any).matching(identifier:"terminal-viewport").firstMatch.tap()
            app.typeText("trames host gui\n")
            let done=app.buttons["完成"]
            XCTAssertTrue(done.waitForExistence(timeout:20),app.debugDescription)
            XCTAssertTrue(app.descendants(matching:.any).matching(identifier:"environment-row-alpine").firstMatch.exists)
            done.tap()
            let closed=XCTNSPredicateExpectation(predicate:NSPredicate(format:"exists == false"),object:done)
            XCTAssertEqual(XCTWaiter.wait(for:[closed],timeout:10),.completed)
        }
    }
    func testLaunchAlpineRotateExitAndReopenPersistentStore() {
        let app=launchApp()
        XCTAssertTrue(app.staticTexts["TRAMES"].waitForExistence(timeout: 20))
        let state = app.staticTexts["session-state"]
        let ready = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label == %@", "Alpine"), object: state)
        XCTAssertEqual(XCTWaiter.wait(for: [ready], timeout: 120), .completed,
            "Alpine state: \(state.exists ? state.label : "missing")")
        XCTAssertTrue(app.staticTexts["cpu-usage"].waitForExistence(timeout:5))
        XCUIDevice.shared.orientation = .landscapeLeft
        defer { XCUIDevice.shared.orientation = .portrait }
        let terminal=app.descendants(matching:.any).matching(identifier:"terminal-viewport").firstMatch
        XCTAssertTrue(terminal.waitForExistence(timeout:10));terminal.tap()
        XCTAssertFalse(app.buttons["Ctrl-C"].exists,"The duplicate App shortcut row must be absent")
        app.typeText("exit\n")
        let exited = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label BEGINSWITH %@", "已退出"), object: state)
        XCTAssertEqual(XCTWaiter.wait(for: [exited], timeout: 30), .completed)
        app.buttons.matching(NSPredicate(format:"identifier BEGINSWITH %@","close-tab-terminal-")).firstMatch.tap()
        app.buttons["session-actions"].coordinate(withNormalizedOffset:CGVector(dx:0.5,dy:0.5)).tap()
        let newTerminal=app.descendants(matching:.any).matching(identifier:"new-terminal-action").firstMatch
        XCTAssertTrue(newTerminal.waitForExistence(timeout:5));newTerminal.tap()
        let reopened = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label == %@", "Alpine"), object: app.staticTexts["session-state"])
        XCTAssertEqual(XCTWaiter.wait(for: [reopened], timeout: 30), .completed)
    }
}
