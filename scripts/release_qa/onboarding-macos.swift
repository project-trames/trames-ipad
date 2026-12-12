// SPDX-License-Identifier: GPL-3.0-or-later
import AppKit
import ApplicationServices
let arguments=CommandLine.arguments
let quitting=arguments[1]=="--quit"
let appURL=URL(fileURLWithPath:arguments[2]).standardizedFileURL
func managerPID()->pid_t? {
    let rows=CGWindowListCopyWindowInfo([.optionOnScreenOnly,.excludeDesktopElements],kCGNullWindowID) as? [[String:Any]] ?? []
    return rows.first(where:{($0[kCGWindowName as String] as? String)=="Trames Dev" && ($0[kCGWindowLayer as String] as? Int)==0}).flatMap{($0[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value}
}
if quitting {
    if let pid=managerPID() {
        let app=AXUIElementCreateApplication(pid);var value:CFTypeRef?
        if AXUIElementCopyAttributeValue(app,kAXWindowsAttribute as CFString,&value) == .success,let windows=value as? [AXUIElement] {
            for window in windows {var name:CFTypeRef?,close:CFTypeRef?;_=AXUIElementCopyAttributeValue(window,kAXTitleAttribute as CFString,&name);if name as? String=="Trames Dev",AXUIElementCopyAttributeValue(window,kAXCloseButtonAttribute as CFString,&close) == .success,let close=close {_=AXUIElementPerformAction(close as! AXUIElement,kAXPressAction as CFString)}}
        }
    }
    let end=Date().addingTimeInterval(10)
    while managerPID() != nil && Date()<end {RunLoop.current.run(until:Date().addingTimeInterval(0.1))}
    exit(managerPID()==nil ? 0 : 1)
}
let configuration=try JSONSerialization.jsonObject(with:Data(contentsOf:URL(fileURLWithPath:arguments[1]))) as! [String:Any]
let cli=configuration["cli"] as! String,name=configuration["name"] as! String,token=configuration["token"] as! String
let output=URL(fileURLWithPath:configuration["output"] as! String)
let upgrading=configuration["mode"] as? String=="upgrade"
func attr(_ e:AXUIElement,_ key:String)->CFTypeRef? { var value:CFTypeRef?;if AXUIElementCopyAttributeValue(e,key as CFString,&value) == .success { return value };return nil }
func text(_ e:AXUIElement,_ key:String)->String { attr(e,key) as? String ?? "" }
func children(_ e:AXUIElement)->[AXUIElement] { attr(e,kAXChildrenAttribute) as? [AXUIElement] ?? [] }
func find(_ root:AXUIElement,_ test:(AXUIElement)->Bool,_ depth:Int=0)->AXUIElement? { if test(root) { return root };if depth>30{return nil};for child in children(root) {if let found=find(child,test,depth+1){return found}};return nil }
func wait(_ seconds:Double=30,_ body:()->Bool)throws {let end=Date().addingTimeInterval(seconds);while Date()<end {if body(){return};RunLoop.current.run(until:Date().addingTimeInterval(0.1))};throw NSError(domain:"QA native UI condition timed out",code:1)}
func press(_ root:AXUIElement,_ titles:[String])throws {var found:AXUIElement?;try wait {found=find(root,{titles.contains(text($0,kAXTitleAttribute)) && text($0,kAXRoleAttribute)==kAXButtonRole});return found != nil};guard AXUIElementPerformAction(found!,kAXPressAction as CFString) == .success else {throw NSError(domain:"QA native button failed",code:2)}}
func invokeCLI(_ args:[String])throws -> Data {let p=Process(),out=Pipe();p.executableURL=URL(fileURLWithPath:cli);p.arguments=args;p.standardOutput=out;p.standardError=FileHandle.nullDevice;try p.run();let bytes=out.fileHandleForReading.readDataToEndOfFile();p.waitUntilExit();guard p.terminationStatus==0 else{throw NSError(domain:"QA CLI query failed",code:Int(p.terminationStatus))};return bytes}
func environments()throws -> [[String:Any]] {try JSONSerialization.jsonObject(with:invokeCLI(["env","list","--json"])) as! [[String:Any]]}
func allWindows(_ app:AXUIElement)->[AXUIElement] {attr(app,kAXWindowsAttribute) as? [AXUIElement] ?? []}
func shot(_ pid:pid_t,_ label:String)throws {let rows=CGWindowListCopyWindowInfo([.optionOnScreenOnly,.excludeDesktopElements],kCGNullWindowID) as? [[String:Any]] ?? [];guard let row=rows.first(where:{($0[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value==pid && ($0[kCGWindowLayer as String] as? Int)==0}) else {throw NSError(domain:"No native UI window to capture",code:3)};let p=Process();p.executableURL=URL(fileURLWithPath:"/usr/sbin/screencapture");p.arguments=["-x","-o","-l",(row[kCGWindowNumber as String] as! NSNumber).stringValue,output.appendingPathComponent(label+".png").path];try p.run();p.waitUntilExit();guard p.terminationStatus==0 else{throw NSError(domain:"Native capture failed",code:3)}}
var currentStage="initial"
func stage(_ value:String) { currentStage=value;try? value.data(using:.utf8)?.write(to:output.appendingPathComponent("stage.log")) }
var result:[String:Any]=["status":"failed","name":name]
do {
    guard AXIsProcessTrusted() else{throw NSError(domain:"Accessibility permission is required",code:5)}
    if !upgrading {guard try environments().isEmpty else{throw NSError(domain:"Fresh Dev registry is not empty",code:5)}}
    let opener=Process();opener.executableURL=URL(fileURLWithPath:"/usr/bin/open");opener.arguments=["-a",appURL.path];try opener.run();opener.waitUntilExit()
    var manager:pid_t?;try wait {manager=managerPID();return manager != nil}
    let root=AXUIElementCreateApplication(manager!)
    try wait { !allWindows(root).isEmpty };stage("first-launch-visible");try shot(manager!,"first-launch")
    if upgrading {
        stage("legacy-fields")
        let rows=try environments()
        try JSONSerialization.data(withJSONObject:rows,options:[.prettyPrinted,.sortedKeys]).write(to:output.appendingPathComponent("upgrade-list.json"))
        guard rows.count==1,rows[0]["name"] as? String==name,rows[0]["error"] is NSNull else{throw NSError(domain:"Current Dev rejected Stable-created data with retired/unknown fields",code:9)}
    } else {
    stage("opening-create");try press(root,["新建环境…","New Environment…"])
    try press(root,["继续","Continue"])
    stage("entering-name");var field:AXUIElement?;try wait {field=allWindows(root).compactMap{find($0,{text($0,kAXRoleAttribute)==kAXTextFieldRole})}.first;return field != nil}
    guard AXUIElementSetAttributeValue(field!,kAXValueAttribute as CFString,name as CFString) == .success else{throw NSError(domain:"Environment name is not editable",code:6)}
    try press(root,["继续","Continue"])
    // Deny clipboard on this disposable environment; no new host access is needed.
    for window in allWindows(root) {if let checkbox=find(window,{text($0,kAXRoleAttribute)==kAXCheckBoxRole}),let checked=attr(checkbox,kAXValueAttribute) as? NSNumber,checked.intValue != 0 {_=AXUIElementPerformAction(checkbox,kAXPressAction as CFString)}}
    stage("create-review");try shot(manager!,"create-review")
    stage("creating-environment");try press(root,["创建环境","Create Environment"])
    try wait(240) {guard let rows=try? environments() else{return false};return rows.contains(where:{$0["name"] as? String==name && $0["error"] is NSNull})}
    stage("environment-created");try shot(manager!,"environment-created")
    }
    stage("starting-environment");try press(root,["启动环境","Start Environment"])
    try wait(60) {(try? environments())?.contains(where:{$0["name"] as? String==name && ($0["state"] as? String)?.hasPrefix("running")==true}) ?? false}
    stage("first-cli-command")
    let nonce="tramesqa"+token
    guard try invokeCLI(["-e",name,"exec","--","/bin/echo",nonce])==Data((nonce+"\n").utf8) else {throw NSError(domain:"Fresh guest CLI command bytes differ",code:7)}
    if upgrading {
        result=["status":"completed","name":name,"assertions":["native_ui_visible":true,"legacy_fields_accepted":true,"old_environment_started":true,"command_output":true],"scope":"Actual Stable-created data and retired fields loaded by current Dev GUI, started through native GUI, exact CLI nonce; no package-installer claim"]
    } else {
        result=["status":"blocked","name":name,"reason":"Computer Use forbids automating the system Terminal application. GUI first launch/create/start and the CLI first command were verified; native Terminal typing remains unverified.","assertions":["empty_first_launch":true,"gui_create":true,"gui_start":true,"cli_first_command":true,"native_terminal_command":false],"scope":"actual Dev data path and original Alpine GUI creation; no custom terminal emulator and no system Terminal automation"]
    }
} catch {result["reason"]="\(error)";result["stage"]=currentStage}
try JSONSerialization.data(withJSONObject:result,options:[.prettyPrinted,.sortedKeys]).write(to:output.appendingPathComponent("native-result.json"))
exit(result["status"] as? String=="completed" ? 0 : 1)
