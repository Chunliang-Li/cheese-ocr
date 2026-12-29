// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit
import PDFKit
import UniformTypeIdentifiers

struct Runtime: Decodable { let python: String; let model: String }
struct ResultSummary: Decodable { let elapsed_sec: Double; let pages: Int; let lines: Int; let differences: Int }

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var window: NSWindow!
    private var input: URL?
    private var output: URL?
    private var task: Process?
    private var compare = false
    private let preview = NSView()
    private let text = NSTextView()
    private let filename = NSTextField(labelWithString: "尚未选择文件")
    private let pageField = NSTextField(string: "1")
    private let mode = NSSegmentedControl(labels: ["自动", "PDF 文本层", "OCR"], trackingMode: .selectOne, target: nil, action: nil)
    private let status = NSTextField(labelWithString: "选择 PDF 或图片，即可开始。")
    private var runButton: NSButton!
    private var stopButton: NSButton!
    private var compareButton: NSButton!
    private var revealButton: NSButton!
    private var saveButton: NSButton!
    private var openButton: NSButton!
    private let spinner = NSProgressIndicator()

    func applicationDidFinishLaunching(_ notification: Notification) {
        window = NSWindow(contentRect: NSRect(x:0,y:0,width:1080,height:690),
                          styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        window.title = "Cheese-OCR · macOS"
        window.minSize = NSSize(width:820,height:480)
        let content = NSView()
        window.contentView = content
        content.translatesAutoresizingMaskIntoConstraints = true
        let title = NSTextField(labelWithString:"Cheese-OCR")
        title.font = .systemFont(ofSize:25,weight:.semibold)
        let subtitle = NSTextField(labelWithString:"语言学文献识别 · 本地运行")
        subtitle.textColor = .secondaryLabelColor
        let heading = NSStackView(views:[title,subtitle]); heading.orientation = .vertical; heading.alignment = .leading; heading.spacing = 3
        openButton = button("打开文件…", #selector(choose)); openButton.keyEquivalent = "o";openButton.keyEquivalentModifierMask = [.command]
        runButton = button("开始识别",#selector(start));runButton.bezelStyle = .rounded; runButton.keyEquivalent = "\r"
        stopButton = button("取消",#selector(stop))
        saveButton = button("导出文本…",#selector(save))
        compareButton = button("双路对照",#selector(toggleCompare))
        revealButton = button("查看裁图",#selector(reveal))
        let header = NSStackView(views:[heading,spacer(),openButton,runButton,stopButton,saveButton])
        header.orientation = .horizontal;header.alignment = .centerY;header.spacing=9
        mode.selectedSegment=0
        filename.lineBreakMode = .byTruncatingMiddle
        filename.setContentCompressionResistancePriority(.defaultLow,for:.horizontal)
        pageField.placeholderString = "1,3-5 或 all"
        pageField.widthAnchor.constraint(equalToConstant:115).isActive = true
        let settings = NSStackView(views:[filename,spacer(),NSTextField(labelWithString:"PDF 页码"),pageField,mode])
        settings.orientation = .horizontal; settings.alignment = .centerY;settings.spacing=10

        let sourceTitle = NSTextField(labelWithString:"原文预览");sourceTitle.font = .systemFont(ofSize:14,weight:.semibold)
        let empty = NSTextField(labelWithString:"打开一份 PDF 或图片");empty.textColor = .secondaryLabelColor
        put(empty,in:preview,center:true)
        let left = NSStackView(views:[sourceTitle,preview]);left.orientation = .vertical;left.alignment = .width;left.spacing=8
        left.edgeInsets = NSEdgeInsets(top:12,left:12,bottom:12,right:12)
        let resultTitle = NSTextField(labelWithString:"识别结果");resultTitle.font = .systemFont(ofSize:14,weight:.semibold)
        let rightHead = NSStackView(views:[resultTitle,spacer(),compareButton,revealButton]);rightHead.orientation = .horizontal;rightHead.alignment = .centerY
        let scroll = NSScrollView();scroll.hasVerticalScroller=true;scroll.borderType = .bezelBorder
        text.font = .systemFont(ofSize:15);text.isRichText=false;text.isVerticallyResizable=true;text.isHorizontallyResizable=false
        text.textContainer?.widthTracksTextView=true;text.autoresizingMask=[.width]
        text.textContainerInset=NSSize(width:9,height:9);scroll.documentView=text
        let right = NSStackView(views:[rightHead,scroll]);right.orientation = .vertical;right.alignment = .width;right.spacing=8
        right.edgeInsets = NSEdgeInsets(top:12,left:12,bottom:12,right:12)
        let split = NSSplitView();split.isVertical=true;split.dividerStyle = .thin
        split.addArrangedSubview(left);split.addArrangedSubview(right)
        left.widthAnchor.constraint(greaterThanOrEqualToConstant:300).isActive=true
        right.widthAnchor.constraint(greaterThanOrEqualToConstant:300).isActive=true
        spinner.style = .spinning;spinner.controlSize = .small;spinner.isDisplayedWhenStopped=false
        status.textColor = .secondaryLabelColor;status.lineBreakMode = .byTruncatingTail
        status.setContentCompressionResistancePriority(.defaultLow,for:.horizontal)
        let badge=NSTextField(labelWithString:"实验版 · CPU");badge.textColor = .secondaryLabelColor
        let footer=NSStackView(views:[spinner,status,spacer(),badge]);footer.orientation = .horizontal;footer.alignment = .centerY;footer.spacing=8
        // Fixed margins and two balanced panes; intrinsic image dimensions must not expand the window.
        let gap1=separator(), gap2=separator(), gap3=separator()
        let body=NSView()
        split.removeArrangedSubview(left);split.removeArrangedSubview(right)
        for v in [left,right] {v.removeFromSuperview();v.translatesAutoresizingMaskIntoConstraints=false;body.addSubview(v)}
        let divider=NSBox();divider.boxType = .separator;divider.translatesAutoresizingMaskIntoConstraints=false;body.addSubview(divider)
        NSLayoutConstraint.activate([
            left.leadingAnchor.constraint(equalTo:body.leadingAnchor),left.topAnchor.constraint(equalTo:body.topAnchor),left.bottomAnchor.constraint(equalTo:body.bottomAnchor),
            divider.leadingAnchor.constraint(equalTo:left.trailingAnchor),divider.widthAnchor.constraint(equalToConstant:1),divider.topAnchor.constraint(equalTo:body.topAnchor),divider.bottomAnchor.constraint(equalTo:body.bottomAnchor),
            right.leadingAnchor.constraint(equalTo:divider.trailingAnchor),right.topAnchor.constraint(equalTo:body.topAnchor),right.bottomAnchor.constraint(equalTo:body.bottomAnchor),right.trailingAnchor.constraint(equalTo:body.trailingAnchor),
            left.widthAnchor.constraint(equalTo:right.widthAnchor)])
        sourceTitle.alignment = .left
        let sections=[header,gap1,settings,gap2,body,gap3,footer]
        for v in sections {v.translatesAutoresizingMaskIntoConstraints=false;content.addSubview(v)}
        NSLayoutConstraint.activate(sections.flatMap {v in [v.leadingAnchor.constraint(equalTo:content.leadingAnchor,constant:18),v.trailingAnchor.constraint(equalTo:content.trailingAnchor,constant:-18)]})
        NSLayoutConstraint.activate([
          header.topAnchor.constraint(equalTo:content.topAnchor,constant:18),header.heightAnchor.constraint(equalToConstant:57),
          gap1.topAnchor.constraint(equalTo:header.bottomAnchor,constant:9),gap1.heightAnchor.constraint(equalToConstant:1),
          settings.topAnchor.constraint(equalTo:gap1.bottomAnchor,constant:8),settings.heightAnchor.constraint(equalToConstant:30),
          gap2.topAnchor.constraint(equalTo:settings.bottomAnchor,constant:8),gap2.heightAnchor.constraint(equalToConstant:1),
          body.topAnchor.constraint(equalTo:gap2.bottomAnchor,constant:4),
          gap3.topAnchor.constraint(equalTo:body.bottomAnchor,constant:4),gap3.heightAnchor.constraint(equalToConstant:1),
          footer.topAnchor.constraint(equalTo:gap3.bottomAnchor,constant:7),footer.heightAnchor.constraint(equalToConstant:23),footer.bottomAnchor.constraint(equalTo:content.bottomAnchor,constant:-12)
        ])
        preview.setContentCompressionResistancePriority(.defaultLow,for:.horizontal)
        preview.setContentCompressionResistancePriority(.defaultLow,for:.vertical)
        scroll.setContentCompressionResistancePriority(.defaultLow,for:.horizontal)
        scroll.setContentCompressionResistancePriority(.defaultLow,for:.vertical)
        window.center();window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true); refresh()
        // Local test entry point: accepting a file on launch only selects it.
        if CommandLine.arguments.count > 1 {
            let f=URL(fileURLWithPath:CommandLine.arguments[1])
            if FileManager.default.fileExists(atPath:f.path) { select(f) }
        }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool {true}
    private func button(_ title:String,_ action:Selector)->NSButton {NSButton(title:title,target:self,action:action)}
    private func spacer()->NSView {let v=NSView();v.setContentHuggingPriority(.defaultLow,for:.horizontal);return v}
    private func separator()->NSBox {let b=NSBox();b.boxType = .separator;return b}
    private func put(_ v:NSView,in parent:NSView,center:Bool=false){
        parent.subviews.forEach{$0.removeFromSuperview()};v.translatesAutoresizingMaskIntoConstraints=false;v.setContentCompressionResistancePriority(.defaultLow,for:.horizontal);v.setContentCompressionResistancePriority(.defaultLow,for:.vertical);parent.addSubview(v)
        if center {NSLayoutConstraint.activate([v.centerXAnchor.constraint(equalTo:parent.centerXAnchor),v.centerYAnchor.constraint(equalTo:parent.centerYAnchor)])}
        else {NSLayoutConstraint.activate([v.leadingAnchor.constraint(equalTo:parent.leadingAnchor),v.trailingAnchor.constraint(equalTo:parent.trailingAnchor),v.topAnchor.constraint(equalTo:parent.topAnchor),v.bottomAnchor.constraint(equalTo:parent.bottomAnchor)])}
    }
    private func refresh(){
        let busy=task != nil
        openButton.isEnabled = !busy;runButton.isEnabled=input != nil && !busy;stopButton.isEnabled=busy
        pageField.isEnabled = input?.pathExtension.lowercased() == "pdf" && !busy
        mode.isEnabled = !busy;saveButton.isEnabled = output != nil && !busy
        compareButton.isEnabled=output != nil && !busy;revealButton.isEnabled=output != nil && !busy
        text.isEditable = !busy && !compare
        compareButton.title=compare ? "返回校订" : "双路对照"
        if busy{spinner.startAnimation(nil)}else{spinner.stopAnimation(nil)}
    }
    @objc private func choose(){
        let p=NSOpenPanel();p.allowedContentTypes=[.pdf,.image];p.allowsMultipleSelection=false;p.canChooseDirectories=false
        if p.runModal() == .OK,let f=p.url{select(f)}
    }
    private func select(_ f:URL){
        input=f;filename.stringValue=f.lastPathComponent;output=nil;text.string="";compare=false
        pageField.stringValue="1";mode.selectedSegment=0
        if f.pathExtension.lowercased() == "pdf"{
            let v=PDFView();v.document=PDFDocument(url:f);v.autoScales=true;v.displayMode = .singlePageContinuous;put(v,in:preview)
        }else{let v=NSImageView(image:NSImage(contentsOf:f) ?? NSImage());v.imageScaling = .scaleProportionallyDown;put(v,in:preview);mode.selectedSegment=2}
        status.stringValue="已选择文件";refresh()
    }
    @objc private func start(){
        guard let source=input,task == nil,let resources=Bundle.main.resourceURL else{return}
        do{
            let config=try JSONDecoder().decode(Runtime.self,from:Data(contentsOf:resources.appendingPathComponent("runtime.json")))
            let base=FileManager.default.urls(for:.applicationSupportDirectory,in:.userDomainMask)[0].appendingPathComponent("Cheese-OCR Mac/Results",isDirectory:true)
            try FileManager.default.createDirectory(at:base,withIntermediateDirectories:true)
            let destination=base.appendingPathComponent(UUID().uuidString,isDirectory:true)
            let logURL=base.appendingPathComponent(destination.lastPathComponent+".log")
            FileManager.default.createFile(atPath:logURL.path,contents:nil)
            let log=try FileHandle(forWritingTo:logURL)
            let job=Process();job.executableURL=URL(fileURLWithPath:config.python)
            job.arguments=[resources.appendingPathComponent("backend.py").path,source.path,"--pages",pageField.stringValue,"--mode",["auto","native","ocr"][max(0,mode.selectedSegment)],"--output",destination.path,"--model",config.model,"--detector",resources.appendingPathComponent("VisionLines").path]
            job.standardOutput=log;job.standardError=log
            task=job;output=nil;compare=false;text.string="";status.stringValue="正在本地识别…";refresh()
            job.terminationHandler={ [weak self] proc in
                try? log.close()
                let data=(try? Data(contentsOf:logURL)) ?? Data()
                DispatchQueue.main.async{
                    guard let self=self else{return}
                    self.task=nil
                    if proc.terminationStatus == 0{
                        do{
                            self.text.string=try String(contentsOf:destination.appendingPathComponent("result.txt"),encoding:.utf8)
                            self.output=destination
                            if let summary=try? JSONDecoder().decode(ResultSummary.self,from:data) {
                                self.status.stringValue="完成 · \(summary.pages) 页 · \(summary.lines) OCR 行 · \(summary.differences) 待核 · \(summary.elapsed_sec) 秒"
                            }else{self.status.stringValue="识别完成"}
                        }catch{self.status.stringValue=error.localizedDescription}
                    }else{self.status.stringValue="识别未完成："+String((String(data:data,encoding:.utf8) ?? "").suffix(500))}
                    self.refresh()
                }
            }
            try job.run()
        }catch{task=nil;status.stringValue=error.localizedDescription;refresh()}
    }
    @objc private func stop(){task?.terminate()}
    @objc private func reveal(){if let dir=output{NSWorkspace.shared.open(dir)}}
    @objc private func toggleCompare(){
        guard let dir=output else{return}
        if compare {text.string=(try? String(contentsOf:dir.appendingPathComponent("result.txt"),encoding:.utf8)) ?? "";compare=false;refresh();return}
        try? text.string.write(to:dir.appendingPathComponent("result.txt"),atomically:true,encoding:.utf8)
        guard let data=try? Data(contentsOf:dir.appendingPathComponent("result.json")),let json=try? JSONSerialization.jsonObject(with:data) as? [String:Any],let pages=json["pages"] as? [[String:Any]] else{return}
        text.string=pages.flatMap { p -> [String] in
            let head="第 \(p["page"] ?? "?") 页"
            guard let lines=p["lines"] as? [[String:Any]]else{return [head,"PDF文本层：",(p["native_text"] as? String) ?? ""]}
            return [head]+lines.map { r in "L\(r["line"] ?? "?") \((r["review"] as? Bool) == true ? "⚠︎ 待核" : "")\nCheese: \(r["cheese"] ?? "")\nVision: \(r["vision"] ?? "")" }
        }.joined(separator:"\n\n");compare=true;refresh()
    }
    @objc private func save(){
        guard output != nil else{return}
        let p=NSSavePanel();p.allowedContentTypes=[.plainText];p.nameFieldStringValue="识别结果.txt"
        if p.runModal() == .OK, let f=p.url{
            do{try text.string.write(to:f,atomically:true,encoding:.utf8);status.stringValue="已保存 "+f.lastPathComponent}
            catch{status.stringValue=error.localizedDescription}
        }
    }
}
@main struct CheeseMac {
    static func main(){
        let app=NSApplication.shared;let delegate=AppDelegate();app.delegate=delegate
        app.setActivationPolicy(.regular);app.run()
        withExtendedLifetime(delegate){}
    }
}
