import AppKit

struct Row:Decodable { let id,name:String; let mode:Int; let at:Double }
struct Snapshot:Decodable {
    let rows:[Row], pin:String, mode:Int, demo:Bool, device:String, issue:String, fps:Double, errors:Int, winner:String
}
let labels=["待机","思考","执行","写入","等待回复","已完成","出错"]
let icons=["circle.dotted","circle.hexagongrid","arrow.triangle.2.circlepath","chevron.left.forwardslash.chevron.right","pause.circle.fill","checkmark.circle.fill","exclamationmark.triangle.fill"]
final class Controller:NSObject,NSApplicationDelegate,NSMenuDelegate {
    private static func pixelRing(_ thinking:Bool)->NSImage {
        let image=NSImage(size:NSSize(width:18,height:18),flipped:false){ _ in
            NSColor.black.setFill()
            let pattern=["0011100","0100010","1000001","1000001","1000001","0100010","0011100"]
            for (y,line) in pattern.enumerated() {
                for (x,bit) in line.enumerated() where bit=="1" {
                    let rect=NSRect(x:0.5+CGFloat(x)*2.5,y:0.5+CGFloat(y)*2.5,width:2,height:2)
                    NSBezierPath(roundedRect:rect,xRadius:0.45,yRadius:0.45).fill()
                }
            }
            if thinking {
                NSBezierPath(roundedRect:NSRect(x:7,y:7,width:4,height:4),xRadius:1,yRadius:1).fill()
            }
            return true
        }
        image.isTemplate=true
        image.accessibilityDescription=thinking ? "Pixel Lab 思考" : "Pixel Lab 待机"
        return image
    }
    private let thinkingRing=Controller.pixelRing(true)
    let item=NSStatusBar.system.statusItem(withLength:NSStatusItem.variableLength)
    let menu=NSMenu()
    var snapshot:Snapshot?
    var process:Process?
    var sink:FileHandle?
    var quitting=false
    var opened=false
    var selfTestStep=0
    var lastReport=Date.distantPast
    func applicationDidFinishLaunching(_ notification:Notification) {
        item.button?.title="Pixel"
        menu.delegate=self
        menu.autoenablesItems=false
        item.menu=menu
        start()
    }
    func start(){
        let p=Process(), input=Pipe(), output=Pipe()
        p.executableURL=URL(fileURLWithPath:"/usr/bin/python3")
        p.arguments=["-B",Bundle.main.resourceURL!.appendingPathComponent("Focus/manager.py").path]
        p.environment=["TMPDIR":NSTemporaryDirectory(),"HOME":NSHomeDirectory(),"PATH":"/usr/bin:/bin:/usr/sbin:/sbin","PYTHONUTF8":"1","PYTHONNOUSERSITE":"1"]
        p.standardInput=input
        p.standardOutput=output
        p.terminationHandler={ [weak self] _ in
            DispatchQueue.main.async {
                guard let me=self,!me.quitting else{return}
                me.sink=nil; me.snapshot=nil; me.item.button?.title="Pixel · 重连"
                DispatchQueue.main.asyncAfter(deadline:.now()+3){ if !me.quitting { me.start() } }
            }
        }
        do {try p.run()} catch {item.button?.title="Pixel · 启动失败";return}
        process=p; sink=input.fileHandleForWriting
        let reader=output.fileHandleForReading
        DispatchQueue.global().async {
            var buffer=Data()
            while true {
                let bytes=reader.availableData
                if bytes.isEmpty {break}
                buffer.append(bytes)
                while let end=buffer.firstIndex(of:10) {
                    if let s=try? JSONDecoder().decode(Snapshot.self,from:buffer.prefix(upTo:end)){
                        DispatchQueue.main.async{self.update(s)}
                    }
                    buffer.removeSubrange(...end)
                }
            }
        }
    }
    func update(_ s:Snapshot){
        snapshot=s
        if Date().timeIntervalSince(lastReport)>10 {
            lastReport=Date()
            let log=URL(fileURLWithPath:NSHomeDirectory()).appendingPathComponent("Library/Logs/PixelLab-status.txt")
            try? "\(lastReport) USB=\(s.device) fps=\(s.fps) errors=\(s.errors) sessions=\(s.rows.count) issue=\(s.issue)".write(to:log,atomically:true,encoding:.utf8)
        }
        let offline=s.device != "已连接"
        let icon=offline ? "cable.connector" : s.mode<0 ? "moon.fill" : icons[s.mode]
        let active=s.rows.filter{$0.mode>0}.count
        let state=s.mode<0 ? "已熄灯" : labels[s.mode]
        item.button?.image = !offline && s.mode == 1 ? thinkingRing : NSImage(systemSymbolName:icon,accessibilityDescription:"PIXEL LAB")
        item.button?.title=offline ? " Pixel" : active>0 ? " \(active)" : ""
        item.button?.toolTip="PIXEL LAB · \(s.device) · \(state)"
        if !opened { build() }
        if CommandLine.arguments.contains("--check-menu") {
            let commands=["mute","auto","preview","auto","quit"]
            let ready=[true,s.mode == -1,s.mode >= 0,s.demo,!s.demo]
            guard selfTestStep < commands.count,ready[selfTestStep] else{return}
            let command=commands[selfTestStep]
            guard let row=menu.items.first(where: { ($0.representedObject as? String)==command }) else{return}
            print("menu",command,s.rows.count,s.device,s.fps,s.errors)
            fflush(stdout)
            selfTestStep+=1
            action(row)
        }
    }
    @discardableResult func add(_ text:String,_ cmd:String="",checked:Bool=false)->NSMenuItem{
        let line=NSMenuItem(title:text,action:cmd.isEmpty ? nil : #selector(action(_:)),keyEquivalent:"")
        line.target=self; line.representedObject=cmd; line.isEnabled = !cmd.isEmpty
        line.state=checked ? .on : .off
        menu.addItem(line)
        return line
    }
    func menuWillOpen(_ menu:NSMenu){build();opened=true}
    func menuDidClose(_ menu:NSMenu){opened=false}
    func build(){
        menu.removeAllItems()
        if let s=snapshot {
            let status=s.mode<0 ? "熄灯" : labels[s.mode]
            add("PIXEL LAB    ·    "+s.device+"    "+(s.fps>0 ? String(format:"%.1f fps",s.fps):""))
            add((s.demo ? "预览" : s.pin.isEmpty ? "自动" : "固定")+"    ·    "+status+"    ·    \(s.rows.filter{$0.mode>0}.count) 个活动会话")
            if !s.issue.isEmpty {add(s.issue)}
            if s.errors>0 {add("本次连接丢帧及错误  \(s.errors)")}
            menu.addItem(.separator())
            add("自动选择会话","auto",checked:s.pin.isEmpty && !s.demo && s.mode>=0)
            if !s.pin.isEmpty && !s.rows.contains(where:{$0.id==s.pin}) {add("固定会话暂无活动")}
            for r in s.rows {
                let name=String(r.name.prefix(25))+(r.name.count>25 ? "…" : "")
                let a=add((s.winner==r.id && s.mode>=0 ? "● " : "")+labels[r.mode]+"    "+name,"pin:"+r.id,checked:s.pin==r.id)
                a.toolTip=r.name+" · "+String(r.id.suffix(6))
            }
            menu.addItem(.separator())
            add(s.mode<0 ? "恢复亮灯" : "暂时熄灯","mute")
            add(s.demo ? "结束预览" : "预览七种灯效",s.demo ? "auto":"preview")
        } else {add("PIXEL LAB · 正在连接")}
        menu.addItem(.separator())
        add("退出 PIXEL LAB","quit")
    }
    @objc func action(_ sender:NSMenuItem){
        guard let c=sender.representedObject as? String else{return}
        if c=="quit"{NSApp.terminate(nil);return}
        try? sink?.write(contentsOf:Data((c+"\n").utf8))
    }
    func applicationWillTerminate(_ notification:Notification){
        quitting=true
        try? sink?.close()
        if let p=process,p.isRunning {p.terminate();p.waitUntilExit()}
    }
}
signal(SIGPIPE,SIG_IGN)
let app=NSApplication.shared
let delegate=Controller()
app.delegate=delegate
app.setActivationPolicy(.accessory)
app.run()
