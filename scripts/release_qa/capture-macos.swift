import ApplicationServices
// SPDX-License-Identifier: GPL-3.0-or-later
import AppKit
import CoreGraphics
let token = CommandLine.arguments[1], output = CommandLine.arguments[2]
let deadline = Date().addingTimeInterval(25)
var matches: [[String:Any]] = []
repeat {
    matches = (CGWindowListCopyWindowInfo([.optionOnScreenOnly,.excludeDesktopElements], kCGNullWindowID) as? [[String:Any]] ?? []).filter {
        ($0[kCGWindowName as String] as? String ?? "").contains("TramesQA:" + token) && ($0[kCGWindowLayer as String] as? Int) == 0
    }
    if !matches.isEmpty { break }
    Thread.sleep(forTimeInterval:0.1)
} while Date() < deadline
if matches.count != 1 { fputs("Expected one actual on-screen QA window; check Screen Recording permission.\n",stderr);exit(2) }
let id = (matches[0][kCGWindowNumber as String] as! NSNumber).stringValue
let process = Process();process.executableURL=URL(fileURLWithPath:"/usr/sbin/screencapture");process.arguments=["-x","-o","-l",id,output]
try process.run();process.waitUntilExit()
if process.terminationStatus != 0 { exit(process.terminationStatus) }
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
           (title as? String ?? "").contains("TramesQA:"+token) {
            var button:CFTypeRef?
            if AXUIElementCopyAttributeValue(window,kAXCloseButtonAttribute as CFString,&button) == .success,let button=button {
                closed=AXUIElementPerformAction(button as! AXUIElement,kAXPressAction as CFString) == .success
            }
        }
    }
    if !closed { exit(5) }
}
exit(0)
