// SPDX-License-Identifier: GPL-3.0-or-later
import XCTest
import UIKit
import SwiftTerm
@testable import Trames

@MainActor
final class TerminalViewportTests: XCTestCase {
    func testAppearanceChangesTerminalDefaultsWithoutReplacingContent() throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x:0,y:0,width:320,height:200)
        let controller=UIViewController();window.rootViewController=controller
        let view=makeViewport();controller.view.addSubview(view)
        window.isHidden=false
        defer {view.updateUiClosed();window.isHidden=true}
        let terminal=view.getTerminal()
        let content=(0..<terminal.rows).map {terminal.getLine(row:$0)?.translateToString()}
        for style:UIUserInterfaceStyle in [.light,.dark,.light] {
            view.traitOverrides.userInterfaceStyle=style
            view.updateTraitsIfNeeded()
            XCTAssertEqual(view.traitCollection.userInterfaceStyle, style)
            view.layoutIfNeeded()
            RunLoop.main.run(until:Date(timeIntervalSinceNow:0.05))
            let traits=UITraitCollection(userInterfaceStyle:style)
            XCTAssertEqual(view.nativeForegroundColor,UIColor.label.resolvedColor(with:traits))
            XCTAssertEqual(view.nativeBackgroundColor,UIColor.systemBackground.resolvedColor(with:traits))
            XCTAssertEqual(view.caretColor,view.nativeForegroundColor)
            XCTAssertTrue(view.getTerminal() === terminal)
            XCTAssertEqual((0..<terminal.rows).map {terminal.getLine(row:$0)?.translateToString()},content)
        }
        XCTAssertNil(InterfaceStyle.system.colorScheme)
        XCTAssertEqual(InterfaceStyle.light.colorScheme,.light)
        XCTAssertEqual(InterfaceStyle.dark.colorScheme,.dark)
    }
    private func makeViewport() -> TerminalViewport {
        let view = TerminalViewport(frame: CGRect(x: 0, y: 0, width: 320, height: 160),
                                    font: .monospacedSystemFont(ofSize: 14, weight: .regular))
        view.feed(text: (0..<100).map { "left-edge-\($0)\r\n" }.joined())
        view.setNeedsLayout()
        view.layoutIfNeeded()
        return view
    }

    func testSystemKeyboardToggleKeepsAccessoryAndInputFocus() throws {
        let previous=UIApplication.shared.connectedScenes.compactMap {$0 as? UIWindowScene}.flatMap(\.windows).first {$0.isKeyWindow}
        let window=UIWindow(windowScene:try XCTUnwrap(previous?.windowScene))
        let host=UIViewController();window.rootViewController=host
        let terminal=makeViewport();host.view.addSubview(terminal)
        window.makeKeyAndVisible()
        defer {terminal.updateUiClosed();window.isHidden=true;previous?.makeKeyAndVisible()}
        XCTAssertTrue(terminal.becomeFirstResponder())
        let accessory=try XCTUnwrap(terminal.keyboardShortcutBar)
        terminal.systemKeyboardPresented=true
        let toggle=try XCTUnwrap(accessory.subviews.first {$0.accessibilityIdentifier=="toggle-system-keyboard"} as? UIButton)
        for _ in 0..<3 {
            toggle.sendActions(for:.touchUpInside)
            XCTAssertTrue(terminal.systemKeyboardHidden)
            XCTAssertTrue(terminal.isFirstResponder)
            XCTAssertTrue(terminal.keyboardShortcutBar === accessory)
            toggle.sendActions(for:.touchUpInside)
            XCTAssertNil(terminal.inputView)
            XCTAssertTrue(terminal.isFirstResponder)
            XCTAssertTrue(terminal.keyboardShortcutBar === accessory)
        }
    }

    func testAccessoryKeysStayAboveTheAppWindowHomeRegion() throws {
        let previous=UIApplication.shared.connectedScenes.compactMap {$0 as? UIWindowScene}.flatMap(\.windows).first {$0.isKeyWindow}
        let window=UIWindow(windowScene:try XCTUnwrap(previous?.windowScene))
        let workspace=WorkspaceModel(prepareEnvironment:false)
        let session=TerminalSession(title:"Alpine",isLocal:true)
        workspace.add(session)
        let host=WorkspaceKeyboardController(workspace:workspace)
        window.rootViewController=host
        window.makeKeyAndVisible();host.updateShortcutBar();host.view.layoutIfNeeded()
        defer {session.terminal.updateUiClosed();window.isHidden=true;previous?.makeKeyAndVisible()}
        let wrapper=try XCTUnwrap(session.terminal.keyboardShortcutBar)
        let narrowPhone=host.traitCollection.userInterfaceIdiom == .phone && window.bounds.width < window.bounds.height
        let safe=narrowPhone ? window.safeAreaLayoutGuide.layoutFrame : window.bounds
        let escape=try XCTUnwrap(wrapper.accessory.subviews.first {$0 is UIButton})
        let toggle=try XCTUnwrap(wrapper.subviews.first {$0.accessibilityIdentifier=="toggle-system-keyboard"})
        for key in [escape,toggle] {
            let frame=key.convert(key.bounds,to:window)
            XCTAssertLessThanOrEqual(frame.maxY,safe.maxY+1)
            XCTAssertGreaterThanOrEqual(frame.minX,safe.minX)
            XCTAssertLessThanOrEqual(frame.maxX,safe.maxX)
        }
    }

    func testAccessoryControllerReservesSystemCornerAndPreservesCtrl() async throws {
        let view=makeViewport();defer {view.updateUiClosed()}
        let wrapper=try XCTUnwrap(view.keyboardShortcutBar)
        let original=wrapper.accessory
        for width:CGFloat in [375,768,1024,768] {
            wrapper.frame=CGRect(x:0,y:0,width:width,height:48)
            wrapper.setNeedsLayout();wrapper.layoutIfNeeded()
            let scroll=try XCTUnwrap(wrapper.subviews.first {$0.accessibilityIdentifier=="terminal-accessory-scroll"} as? UIScrollView)
            XCTAssertGreaterThan(scroll.bounds.width,0)
            XCTAssertGreaterThanOrEqual(scroll.frame.minX,wrapper.safeAreaInsets.left)
            XCTAssertLessThanOrEqual(scroll.frame.maxX,width-TerminalKeyboardAccessory.trailingClearance-TerminalKeyboardAccessory.keyboardDismissWidth)
            XCTAssertGreaterThan(scroll.contentSize.width,375)
            XCTAssertTrue(scroll.touchesShouldCancel(in:try XCTUnwrap(original.subviews.first {$0 is UIButton})))
            for case let key as UIButton in original.subviews { XCTAssertGreaterThanOrEqual(key.bounds.width,44) }
            scroll.setContentOffset(CGPoint(x:max(0,scroll.contentSize.width-scroll.bounds.width),y:0),animated:false)
            let toggle=try XCTUnwrap(original.subviews.first {$0.accessibilityIdentifier=="terminal-extended-keyboard-toggle"})
            let frame=toggle.convert(toggle.bounds,to:wrapper)
            XCTAssertLessThanOrEqual(frame.maxX,width-TerminalKeyboardAccessory.trailingClearance)
            XCTAssertGreaterThan(frame.width,0)
            let control=try XCTUnwrap(original.subviews.first {$0.accessibilityIdentifier=="terminal-control-modifier"} as? UIButton)
            control.sendActions(for:.touchDown)
            XCTAssertTrue(original.controlModifier);XCTAssertTrue(view.controlModifier)
            view.insertText("c")
            XCTAssertFalse(original.controlModifier);XCTAssertFalse(view.controlModifier)
            // Rebuild after the parent's deferred binding has already run.
            // UIKit can resize the child in a later keyboard layout pass.
            try await Task.sleep(for:.milliseconds(20))
            // UIKit assigns the child's bounds after its parent's layout;
            // this invokes SwiftTerm's real key-rebuilding bounds observer.
            original.bounds=CGRect(origin:original.bounds.origin,size:original.bounds.size)
            try await Task.sleep(for:.milliseconds(20))
            XCTAssertNotNil(original.subviews.first {$0.accessibilityIdentifier=="terminal-extended-keyboard-toggle"})
            let rebuilt=try XCTUnwrap(original.subviews.first {$0.accessibilityIdentifier=="terminal-control-modifier"} as? UIButton)
            rebuilt.sendActions(for:.touchDown)
            XCTAssertTrue(original.controlModifier);XCTAssertTrue(view.controlModifier)
            view.insertText("c")
            XCTAssertFalse(original.controlModifier);XCTAssertFalse(view.controlModifier)
            let mouse=try XCTUnwrap(original.subviews.first {$0.accessibilityIdentifier=="terminal-mouse-mode-toggle"} as? UIButton)
            XCTAssertEqual(mouse.isSelected,view.allowMouseReporting)
            let before=view.allowMouseReporting
            mouse.sendActions(for:.touchDown)
            XCTAssertEqual(view.allowMouseReporting,!before)
            XCTAssertEqual(mouse.isSelected,!before)
            mouse.sendActions(for:.touchDown)
            XCTAssertEqual(view.allowMouseReporting,before)
            XCTAssertEqual(mouse.isSelected,before)
            let keyboardToggle=try XCTUnwrap(original.subviews.first {$0.accessibilityIdentifier=="terminal-extended-keyboard-toggle"} as? UIButton)
            XCTAssertFalse(keyboardToggle.isSelected)
            XCTAssertEqual(keyboardToggle.accessibilityValue,L10n.text("已收起"))
            let collapsedImage=try XCTUnwrap(keyboardToggle.image(for:.normal)?.pngData())
            keyboardToggle.sendActions(for:.touchDown)
            XCTAssertFalse(keyboardToggle.isSelected)
            XCTAssertEqual(keyboardToggle.accessibilityValue,L10n.text("已展开"))
            let expandedImage=try XCTUnwrap(keyboardToggle.image(for:.normal)?.pngData())
            XCTAssertNotEqual(collapsedImage,expandedImage)
            keyboardToggle.sendActions(for:.touchDown)
            XCTAssertEqual(keyboardToggle.accessibilityValue,L10n.text("已收起"))
        }
    }

    func testGestureAndProgrammaticOffsetsKeepTheLeftEdgeAndVerticalScroll() {
        let view = makeViewport()
        defer { view.updateUiClosed() }
        XCTAssertGreaterThan(view.contentSize.height, view.bounds.height)
        for x: CGFloat in [-120, 120] {
            view.contentOffset = CGPoint(x: x, y: 100)
            XCTAssertEqual(view.contentOffset.x, 0)
            XCTAssertEqual(view.bounds.minX, 0)
            XCTAssertEqual(view.contentOffset.y, 100)
            view.setContentOffset(CGPoint(x: x, y: 200), animated: false)
            XCTAssertEqual(view.contentOffset.x, 0)
            XCTAssertEqual(view.contentOffset.y, 200)
            view.bounds.origin = CGPoint(x: x, y: 150)
            XCTAssertEqual(view.bounds.minX, 0)
            XCTAssertEqual(view.bounds.minY, 150)
        }
    }

    func testRotationKeyboardAndFractionalResizesKeepColumnsInsideViewport() {
        let view = makeViewport()
        defer { view.updateUiClosed() }
        let portraitColumns = view.getTerminal().cols
        for size in [CGSize(width: 640, height: 160), CGSize(width: 320, height: 80),
                     CGSize(width: 319.75, height: 80), CGSize(width: 320, height: 160)] {
            view.frame.size = size
            view.setNeedsLayout()
            view.layoutIfNeeded()
            XCTAssertEqual(view.contentSize.width, size.width)
            XCTAssertLessThanOrEqual(view.getOptimalFrameSize().width, size.width)
            XCTAssertEqual(view.bounds.minX, 0)
            if size.width == 640 { XCTAssertGreaterThan(view.getTerminal().cols, portraitColumns) }
        }
        XCTAssertEqual(view.getTerminal().cols, portraitColumns)
    }

    func testHostKeepsWholeRowsAndAlignedScrollbackAfterResizeAndClear() {
        let terminal=makeViewport()
        let host=TerminalViewportHost(terminal:terminal)
        // Use the hosted viewport: UIKit must retain the spare space outside
        // the scroll view even as keyboard/window geometry changes.
        defer {terminal.updateUiClosed()}
        for size in [CGSize(width:320,height:160),CGSize(width:640,height:321.5),
                     CGSize(width:319.75,height:83.25),CGSize(width:320,height:160)] {
            host.frame.size=size;host.setNeedsLayout();host.layoutIfNeeded()
            terminal.feed(text:(0..<60).map {"row-\($0)\r\n"}.joined())
            terminal.layoutIfNeeded()
            let rowHeight=terminal.getOptimalFrameSize().height/CGFloat(terminal.getTerminal().rows)
            XCTAssertEqual(terminal.bounds.height,terminal.getOptimalFrameSize().height,accuracy:0.001)
            XCTAssertLessThanOrEqual(terminal.frame.maxY,host.bounds.height)
            XCTAssertLessThan(host.bounds.height-terminal.frame.maxY,rowHeight)
            XCTAssertEqual(terminal.bounds.minY/rowHeight,(terminal.bounds.minY/rowHeight).rounded(),accuracy:0.001)
            terminal.feed(text:"\u{1b}[H\u{1b}[2J")
            terminal.layoutIfNeeded()
            XCTAssertEqual(terminal.bounds.minY/rowHeight,(terminal.bounds.minY/rowHeight).rounded(),accuracy:0.001)
            XCTAssertEqual(terminal.bounds.width,size.width)
        }
    }

    func testWideOutputAndContentSizeChangesCannotEnableHorizontalScrolling() {
        let view = makeViewport()
        defer { view.updateUiClosed() }
        view.feed(text: String(repeating: "wide-output ", count: 100) + "\r\n")
        let scrollbackHeight = view.contentSize.height
        view.contentSize = CGSize(width: 2000, height: scrollbackHeight)
        XCTAssertEqual(view.contentSize.width, view.bounds.width)
        XCTAssertEqual(view.contentSize.height, scrollbackHeight)
        XCTAssertFalse(view.alwaysBounceHorizontal)
        XCTAssertFalse(view.showsHorizontalScrollIndicator)
        XCTAssertEqual(view.contentInsetAdjustmentBehavior, .never)
    }

    func testProgressRedrawAtRightmostColumnPreservesOldAndNewLeftEdges() {
        let view = makeViewport()
        defer { view.updateUiClosed() }
        view.feed(text: "\u{1b}[2J\u{1b}[3J\u{1b}[H")
        let columns = view.getTerminal().cols
        let rows = view.getTerminal().rows
        view.feed(text: String(repeating: "LEFT-HISTORY\r\n", count: rows - 1))
        for percent in [0, 25, 50, 75, 100] {
            // apk-tools 2.14 print.c emits ESC 7, "%3i%% ", a columns-6 bar,
            // then ESC 8 + CSI 0 K. It flushes before restoring the cursor.
            let width = columns - 6
            let filled = width * percent / 100
            let bar = String(repeating: "\u{2588}", count: filled) + String(repeating: " ", count: width - filled)
            let output = "\u{1b}7" + String(format: "%3d%% ", percent) + bar
            // Replay one byte at a time to cover split escape sequences and
            // split UTF-8 progress glyphs in separate PTY output chunks.
            for byte in output.utf8 { view.feed(byteArray: [byte][...]) }
            XCTAssertEqual(view.getTerminal().getCursorLocation().x, columns - 1)
            XCTAssertEqual(view.getTerminal().getCursorLocation().y, rows - 1)
            XCTAssertEqual(view.bounds.minX, 0)
            XCTAssertEqual(view.contentSize.width, view.bounds.width)
            XCTAssertTrue(view.getTerminal().getLine(row: 0)?.translateToString(trimRight: true).hasPrefix("LEFT-HISTORY") == true)
            for byte in "\u{1b}8\u{1b}[0K".utf8 { view.feed(byteArray: [byte][...]) }
            XCTAssertEqual(view.getTerminal().getCursorLocation().x, 0)
        }
        view.feed(text: "\r\nLEFT-NEW")
        XCTAssertTrue(view.getTerminal().getLine(row: rows - 1)?.translateToString(trimRight: true).hasPrefix("LEFT-NEW") == true)
        XCTAssertEqual(view.contentOffset.x, 0)
    }
}
