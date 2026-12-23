import ApplicationServices
// SPDX-License-Identifier: GPL-3.0-or-later
import AppKit
import CoreGraphics
import Carbon.HIToolbox
let token = CommandLine.arguments[1], output = CommandLine.arguments[2]
let exactTitle = CommandLine.arguments.first(where: { $0.hasPrefix("--title=") }).map { String($0.dropFirst(8)) }
let absent = CommandLine.arguments.contains("--expect-absent")
func matchesTitle(_ value:String) -> Bool { exactTitle.map { value == $0 } ?? value.contains("TramesQA:"+token) }
let deadline = Date().addingTimeInterval(absent ? 0 : 25)
var matches: [[String:Any]] = []
repeat {
    matches = (CGWindowListCopyWindowInfo([.optionOnScreenOnly,.excludeDesktopElements], kCGNullWindowID) as? [[String:Any]] ?? []).filter {
        matchesTitle($0[kCGWindowName as String] as? String ?? "") && ($0[kCGWindowLayer as String] as? Int) == 0
    }
    if !matches.isEmpty { break }
    Thread.sleep(forTimeInterval:0.1)
} while Date() < deadline
if absent { exit(matches.isEmpty ? 0 : 6) }
if matches.count != 1 { fputs("Expected one actual on-screen QA window; check Screen Recording permission.\n",stderr);exit(2) }
let ownerPID=(matches[0][kCGWindowOwnerPID as String] as! NSNumber).int32Value
// AppKit suspends Metal presentation while every window is occluded.
// Activate only the Dev renderer that owns the unique QA window.
if let owner=NSRunningApplication(processIdentifier:ownerPID),
   owner.executableURL?.standardizedFileURL == FileManager.default.homeDirectoryForCurrentUser
       .appendingPathComponent("Applications/Trames Dev.app/Contents/MacOS/trames-mac-run"),
   !owner.isActive {
    owner.activate(options:[.activateAllWindows])
}
let input=CommandLine.arguments.first(where: { $0.hasPrefix("--input=") }).flatMap { Data(base64Encoded:String($0.dropFirst(8))) }.flatMap { String(data:$0,encoding:.utf8) }
let resize=CommandLine.arguments.contains("--resize")
if input != nil || resize {
    guard AXIsProcessTrusted() else { exit(3) }
    let app=AXUIElementCreateApplication(ownerPID)
    var value:CFTypeRef?
    guard AXUIElementCopyAttributeValue(app,kAXWindowsAttribute as CFString,&value) == .success,let windows=value as? [AXUIElement] else { exit(4) }
    var found=false
    for window in windows {
        var name:CFTypeRef?
        if AXUIElementCopyAttributeValue(window,kAXTitleAttribute as CFString,&name) == .success && matchesTitle(name as? String ?? "") {
            if resize {
                var size=CGSize(width:900,height:600)
                guard let v=AXValueCreate(.cgSize,&size),AXUIElementSetAttributeValue(window,kAXSizeAttribute as CFString,v) == .success else { exit(7) }
            }
            _=AXUIElementPerformAction(window,kAXRaiseAction as CFString);found=true
        }
    }
    guard found else { exit(8) }
    NSRunningApplication(processIdentifier:ownerPID)?.activate(options:.activateIgnoringOtherApps)
    if let input=input {
        Thread.sleep(forTimeInterval:0.2)
        let keyCodes:[Character:CGKeyCode] = ["a":0,"s":1,"d":2,"f":3,"h":4,"g":5,"z":6,"x":7,"c":8,"v":9,"b":11,"q":12,"w":13,"e":14,"r":15,"y":16,"t":17,"1":18,"2":19,"3":20,"4":21,"6":22,"5":23,"9":25,"7":26,"8":28,"0":29,"o":31,"u":32,"i":34,"p":35,"l":37,"j":38,"k":40,"n":45,"m":46]
        // These physical key codes assume the US layout. A composing input
        // method may consume Return or convert parts of the random token.
        let keys = input.compactMap { keyCodes[$0] }
        guard keys.count == input.count,
              NSWorkspace.shared.frontmostApplication?.processIdentifier == ownerPID else { exit(9) }
        func enabledLayout(_ name: String) -> TISInputSource? {
            let filter = [kTISPropertyInputSourceID as String: "com.apple.keylayout." + name] as CFDictionary
            guard let list = TISCreateInputSourceList(filter, false)?.takeRetainedValue(),
                  let first = (list as NSArray).firstObject else { return nil }
            return (first as! TISInputSource)
        }
        guard let original = TISCopyCurrentKeyboardInputSource()?.takeRetainedValue(),
              let layout = enabledLayout("ABC") ?? enabledLayout("US") else { exit(10) }
        let switched = !CFEqual(original, layout)
        if switched {
            guard TISSelectInputSource(layout) == noErr else { exit(10) }
            Thread.sleep(forTimeInterval:0.2)
        }
        for key in keys + [36] {
            for down in [true,false] { CGEvent(keyboardEventSource:nil,virtualKey:key,keyDown:down)?.postToPid(ownerPID) }
        }
        if switched {
            Thread.sleep(forTimeInterval:0.3)
            if let current = TISCopyCurrentKeyboardInputSource()?.takeRetainedValue(), CFEqual(current, layout) {
                guard TISSelectInputSource(original) == noErr else { exit(11) }
            }
        }
    }
    Thread.sleep(forTimeInterval:0.3)
}
let id = (matches[0][kCGWindowNumber as String] as! NSNumber).stringValue
let process = Process();process.executableURL=URL(fileURLWithPath:"/usr/sbin/screencapture");process.arguments=["-x","-o","-l",id,output]
try process.run();process.waitUntilExit()
if process.terminationStatus != 0 { exit(process.terminationStatus) }
let number=(matches[0][kCGWindowNumber as String] as! NSNumber).uint32Value
let current=(CGWindowListCopyWindowInfo([.optionIncludingWindow],number) as? [[String:Any]])?.first
let before=matches[0][kCGWindowBounds as String] as? [String:Double] ?? [:]
let after=current?[kCGWindowBounds as String] as? [String:Double] ?? [:]
let metadata:[String:Any] = ["width":after["Width"] ?? 0,"height":after["Height"] ?? 0,"before_width":before["Width"] ?? 0,"before_height":before["Height"] ?? 0,"resize_requested":resize]
try JSONSerialization.data(withJSONObject:metadata).write(to:URL(fileURLWithPath:output+".metadata.json"))

if CommandLine.arguments.contains("--close") {
    guard AXIsProcessTrusted() else { fputs("QA native close requires Accessibility permission.\n",stderr);exit(3) }
    let pid=(matches[0][kCGWindowOwnerPID as String] as! NSNumber).int32Value
    let application=AXUIElementCreateApplication(pid)
    var value:CFTypeRef?
    guard AXUIElementCopyAttributeValue(application,kAXWindowsAttribute as CFString,&value) == .success,
          let windows=value as? [AXUIElement] else { exit(4) }
    var closed=false
    for window in windows {
        var title:CFTypeRef?
        if AXUIElementCopyAttributeValue(window,kAXTitleAttribute as CFString,&title) == .success,
           matchesTitle(title as? String ?? "") {
            var button:CFTypeRef?
            if AXUIElementCopyAttributeValue(window,kAXCloseButtonAttribute as CFString,&button) == .success,let button=button {
                closed=AXUIElementPerformAction(button as! AXUIElement,kAXPressAction as CFString) == .success
            }
        }
    }
    if !closed { exit(5) }
}
exit(0)
