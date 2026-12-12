// SPDX-License-Identifier: GPL-3.0-or-later
import AppKit
let configuration=URL(fileURLWithPath:CommandLine.arguments[1])
let value=try JSONSerialization.jsonObject(with:Data(contentsOf:configuration)) as! [String:Any]
let board=NSPasteboard.general
var saved:[NSPasteboardItem]=[]
for original in board.pasteboardItems ?? [] {
    let item=NSPasteboardItem()
    for type in original.types {
        guard let data=original.data(forType:type) else { fputs("Cannot preserve every original clipboard format\n",stderr);exit(2) }
        item.setData(data,forType:type)
    }
    saved.append(item)
}
let host=value["host_text"] as! String, guest=value["guest_text"] as! String
var changed=false
func execute(_ key:String,_ input:Data=Data()) throws -> Data {
    let argv=value[key] as! [String]
    let process=Process(), stdin=Pipe(), stdout=Pipe(), stderrPipe=Pipe()
    process.executableURL=URL(fileURLWithPath:argv[0]);process.arguments=Array(argv.dropFirst())
    process.standardInput=stdin;process.standardOutput=stdout;process.standardError=stderrPipe
    try process.run();stdin.fileHandleForWriting.write(input);try stdin.fileHandleForWriting.close()
    // The guest control command itself has a bounded 15 second RPC timeout.
    let deadline=Date().addingTimeInterval(25)
    while process.isRunning && Date()<deadline { Thread.sleep(forTimeInterval:0.05) }
    if process.isRunning { process.terminate();Thread.sleep(forTimeInterval:0.1);if process.isRunning { kill(process.processIdentifier,SIGKILL) } }
    process.waitUntilExit()
    let data=stdout.fileHandleForReading.readDataToEndOfFile()
    guard process.terminationStatus==0 else { throw NSError(domain:"QA guest clipboard command failed",code:Int(process.terminationStatus)) }
    return data
}
var code:Int32=1
board.clearContents();board.setString(host,forType:.string);changed=true
 do {
    guard try execute("get_argv")==Data(host.utf8) else { throw NSError(domain:"Host to guest clipboard bytes differ",code:1) }
    _=try execute("set_argv",Data(guest.utf8))
    guard board.string(forType:.string)==guest else { throw NSError(domain:"Guest to host clipboard bytes differ",code:1) }
    code=0
 } catch { fputs("\(error)\n",stderr) }
if changed {
    let current=board.string(forType:.string)
    if current==host || current==guest { board.clearContents();if !saved.isEmpty { board.writeObjects(saved) } }
    else { fputs("Clipboard changed externally; leaving that new value untouched\n",stderr);code=3 }
}
exit(code)
