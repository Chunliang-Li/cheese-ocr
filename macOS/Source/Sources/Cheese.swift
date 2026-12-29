// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import SwiftUI
import AppKit
import UniformTypeIdentifiers

@main enum Bootstrap {
    @MainActor static func main() {
        let args = Array(CommandLine.arguments.dropFirst())
        if args.first == "--cli" {
            let helper = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/cheese-cli")
            let ptrs = ([helper.path] + args).map { strdup($0) } + [nil]
            ptrs.withUnsafeBufferPointer { _ = execv(helper.path, $0.baseAddress!) }
            FileHandle.standardError.write(Data("无法启动独立命令行组件。\n".utf8))
            exit(1)
        }
        CheeseApplication.main()
    }
}
final class Delegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    @MainActor func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.activate(ignoringOtherApps:true)
        ComponentUpdates.shared.didLaunch()
    }
    @MainActor func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        let studio = Studio.shared
        if studio.exporting {
            studio.issue = "正在导出，请等文件写完再退出。"
            return .terminateCancel
        }
        if (studio.changes || studio.busy) &&
            !studio.confirm("退出 cheese-ocr？","正在进行的识别会停止，未导出的校订会丢失。","退出") { return .terminateCancel }
        return .terminateNow
    }
    @MainActor func applicationWillTerminate(_ notification: Notification) {
        ComponentUpdates.shared.willTerminate()
        Studio.shared.cleanup()
    }
    @MainActor func application(_ sender: NSApplication, open urls: [URL]) {
        NSApp.windows.first(where: { $0.canBecomeMain })?.makeKeyAndOrderFront(nil)
        Studio.shared.add(urls)
    }
}
struct CheeseApplication: App {
    @NSApplicationDelegateAdaptor(Delegate.self) var delegate
    @StateObject private var studio = Studio.shared
    @StateObject private var updates = ComponentUpdates.shared
    var body: some Scene {
        Window("cheese-ocr", id: "studio") {
            Workspace(studio:studio, updates:updates)
                .frame(minWidth:940,minHeight:600)
                .onAppear { NSApp.windows.first?.setFrameAutosaveName("CheeseStudio") }
        }
        .defaultSize(width:1140,height:715)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("添加文件…") { studio.open() }.keyboardShortcut("o")
                Button("粘贴图片并识别") { studio.paste() }.keyboardShortcut("v",modifiers:[.command,.shift]).disabled(studio.locked)
                Button("截图识别") { studio.capture() }.keyboardShortcut("s",modifiers:[.command,.shift]).disabled(studio.locked)
                Divider()
                Button("导出文档为 TXT…") { studio.export("txt") }.keyboardShortcut("s").disabled(!studio.canExport)
                Button("导出文档为 Word (.docx)…") { studio.export("docx") }.disabled(!studio.canExport)
            }
            CommandGroup(replacing: .help) {
                Button("使用说明") { NSWorkspace.shared.open(resources.appendingPathComponent("使用说明.txt")) }
                Button("试读语言学样页") { studio.demo(layout: false) }.disabled(studio.locked)
                Button("试读图表样页") { studio.demo(layout: true) }.disabled(studio.locked)
                Divider()
                Button("检测更新…") { updates.checkManually() }
                    .disabled(updates.panel != nil || studio.authorPanel != nil)
                Divider()
                Button("贡献者与鸣谢…") { studio.authorPanel = .credits }
                Button("关注作者…") { studio.authorPanel = .follow }
                Button("查看开源许可") { NSWorkspace.shared.open(resources.appendingPathComponent("Licenses")) }
                Link("查看 GitHub 项目", destination: projectHomepage)
            }
        }
        Settings { ComponentUpdateSettings(updates: updates) }
    }
}

private let projectHomepage = URL(string: "https://github.com/Chunliang-Li/cheese-ocr")!
private let gold = Color(red: 1,green: 0.755,blue: 0.04)
private struct Primary: ButtonStyle {
    @Environment(\.isEnabled) var enabled
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.system(size:13,weight:.semibold))
            .foregroundStyle(Color.black.opacity(0.86))
            .frame(minWidth:114,minHeight:32)
            .background(RoundedRectangle(cornerRadius:8).fill(gold.opacity(configuration.isPressed ? 0.68 : 1)))
            .opacity(enabled ? 1 : 0.48)
    }
}

struct Workspace: View {
    @ObservedObject var studio: Studio
    @ObservedObject var updates: ComponentUpdates
    @State private var targeted = false
    @Environment(\.openWindow) var openWindow
    private var needsWork: Bool { studio.jobs.contains { !$0.pending.isEmpty || $0.pageList.isEmpty } }

    var body: some View {
        VStack(spacing:0) {
            topBar
            Divider()
            HStack(spacing:0) {
                side.frame(width:224)
                Divider()
                if let job = studio.current {
                    HSplitView {
                        OriginalPane(studio:studio, job:job).frame(minWidth:308,maxWidth:.infinity).id(job.id)
                        ProofPane(studio:studio, job:job).frame(minWidth:320,maxWidth:.infinity)
                    }
                } else { welcome }
            }
            Divider()
            HStack(spacing:8) {
                if studio.busy || studio.exporting { ProgressView().controlSize(.mini).scaleEffect(0.9) }
                else { Image(systemName:studio.message == "就绪" ? "checkmark.circle" : "info.circle").foregroundStyle(.secondary) }
                Text(studio.message).lineLimit(1).truncationMode(.middle)
                if studio.busy { ProgressView(value:studio.fraction).frame(width:120) }
                Spacer()
                if updates.updateCount > 0 {
                    Button { updates.panel = .results } label: {
                        Label("有 \(updates.updateCount) 项更新", systemImage: "arrow.up.circle").fontWeight(.semibold)
                    }.buttonStyle(.plain).foregroundStyle(.primary).fixedSize().help("查看已检测到的组件更新")
                }
                Button { updates.checkManually() } label: {
                    Label("检测更新", systemImage: "arrow.triangle.2.circlepath")
                }.buttonStyle(.plain).fixedSize().help("从 GitHub 检测组件更新，不下载或安装")
                Button { studio.authorPanel = .follow } label: {
                    Label("关注作者", systemImage: "qrcode")
                }.buttonStyle(.plain).help("微信扫码关注「芝士语素周期表」").fixedSize()
                ProjectStar().buttonStyle(.plain).fixedSize()
                Divider().frame(height: 13).padding(.horizontal, 4)
                Image(systemName:"lock.fill").font(.system(size:10))
                Text("本机识别  ·  Cheese-ocr-V1  ·  CPU").fixedSize()
            }.font(.system(size:11.5)).foregroundStyle(.secondary).padding(.horizontal,16).frame(height:30)
        }
        .background(Color(nsColor:.windowBackgroundColor))
        .overlay {
            if targeted { RoundedRectangle(cornerRadius:10).strokeBorder(gold,lineWidth:3).padding(4).allowsHitTesting(false) }
        }
        .dropDestination(for:URL.self) { urls,_ in
            guard urls.contains(where: \.isFileURL) else { return false }
            studio.add(urls); return true
        } isTargeted: { targeted = $0 }
        .sheet(item: $studio.authorPanel) { Acknowledgements(panel: $0) }
        .sheet(item: $updates.panel, onDismiss: { updates.panelClosed() }) { panel in
            switch panel {
            case .permission: UpdatePermission(updates: updates)
            case .results: ComponentUpdateResults(updates: updates)
            }
        }
        .alert("cheese-ocr",isPresented:Binding(get:{ studio.issue != nil }, set:{ if !$0 { studio.issue = nil } })) {
            Button("好",role:.cancel) { studio.issue = nil }
        } message: { Text(studio.issue ?? "") }
    }

    private var topBar: some View {
        HStack(spacing:14) {
            HStack(spacing:10) {
                Image(nsImage:NSApplication.shared.applicationIconImage).resizable().frame(width:32,height:32)
                VStack(alignment:.leading,spacing:1) {
                    Text("cheese-ocr").font(.system(size:16,weight:.bold))
                    Text("语言学识读工作台 · v1.0.0").font(.system(size:11)).foregroundStyle(.secondary)
                }
            }.frame(width:192,alignment:.leading)
            Button { studio.open() } label: { Label("添加文件",systemImage:"folder.badge.plus") }.help("添加图片、PDF 或文件夹  ⌘O")
            Button { studio.paste() } label: { Label("粘贴图片",systemImage:"doc.on.clipboard") }
                .disabled(studio.locked).help("读取剪贴板中的图片  ⇧⌘V")
            Button { studio.capture() } label: { Label("截图",systemImage:"viewfinder") }
                .disabled(studio.locked).help("框选屏幕并识别  ⇧⌘S")
            Spacer()
            Button { studio.authorPanel = .credits } label: {
                HStack(spacing: 5) {
                    Image(systemName: "heart.fill").foregroundStyle(gold).accessibilityHidden(true)
                    Text("鸣谢").fontWeight(.semibold)
                }
                .padding(.horizontal, 11).frame(height: 32)
                .background(RoundedRectangle(cornerRadius: 7).fill(gold.opacity(0.20)))
            }.buttonStyle(.plain).fixedSize().help("贡献者与鸣谢")
            if studio.busy {
                Button(studio.paused ? "继续" : "页间暂停") { studio.paused.toggle() }
                Button("停止",role:.destructive) { studio.stop() }
            } else {
                Button { studio.start() } label: {
                    Label(needsWork || studio.jobs.isEmpty ? "开始识别" : "重识本页",systemImage:"play.fill")
                }.buttonStyle(Primary()).keyboardShortcut(.return, modifiers:.command)
                    .disabled(studio.jobs.isEmpty || studio.locked)
            }
            Menu {
                Button("纯文本  (.txt)") { studio.export("txt") }
                Button(studio.current?.done.contains(where: { studio.current?.results[$0]?.original.layout != nil }) == true ? "结构化 Markdown  (.md)" : "Markdown  (.md)") { studio.export("md") }
                Button("Word  (.docx)") { studio.export("docx") }.disabled(!studio.canExport)
                Button("可搜索 PDF  (.pdf)") { studio.export("pdf") }
                if studio.jobs.count > 1 {
                    Divider()
                    Menu("合并队列内已识别的页面") {
                        Button("纯文本…") { studio.export("txt",all:true) }
                        Button("Markdown…") { studio.export("md",all:true) }
                        Button("Word (.docx)…") { studio.export("docx",all:true) }
                        Button("可搜索 PDF…") { studio.export("pdf",all:true) }
                    }
                }
            } label: { Label("导出",systemImage:"square.and.arrow.up") }
                .fixedSize().disabled(studio.locked || !studio.jobs.contains { !$0.done.isEmpty })
        }.buttonStyle(.bordered).controlSize(.large).padding(.horizontal,18).frame(height:63)
    }

    private var side: some View {
        VStack(alignment:.leading,spacing:0) {
            HStack {
                Text("文件队列").fontWeight(.semibold)
                Text("\(studio.jobs.count)").font(.caption).foregroundStyle(.secondary)
                Spacer()
                if !studio.jobs.isEmpty {
                    Button("清空") { studio.clear() }.buttonStyle(.plain).foregroundStyle(.secondary).disabled(studio.locked)
                }
            }.padding(.horizontal,16).frame(height:44)
            if studio.jobs.isEmpty {
                Text("添加文件后，可按顺序批量识别。")
                    .font(.callout).foregroundStyle(.secondary).padding(.horizontal,16).padding(.top,4)
                Spacer()
            } else {
                ScrollView {
                    LazyVStack(spacing:4) {
                        ForEach(studio.jobs) { job in
                            queueRow(job)
                        }
                    }.padding(.horizontal,8)
                }
            }
            Divider()
            VStack(alignment:.leading,spacing:13) {
                Text("识别设置").fontWeight(.semibold)
                Picker("模式",selection:$studio.method) {
                    ForEach(Method.allCases,id:\.self) { method in Text(method.rawValue).tag(method) }
                }.help("完整排版用 PP-DocLayout-L 分区，按表格类型识别结构和单元格，交给 Cheese 逐格重读。整页识别自动判栏，双栏文献强制分栏，按行切分适合规整的单栏扫描件。单行音标用于裁好的横排文字行。")
                HStack(spacing:9) {
                    Text("页码")
                    TextField("全部，如 1,3-5",text: Binding(get:{ studio.current?.selection ?? "" },set:{ studio.setRange($0) }))
                        .disabled((studio.current?.count ?? 0) < 2)
                        .help("仅应用于当前文件。留空选择全部页面。")
                }
                Picker("PDF",selection:$studio.dpi) {
                    ForEach([144,200,240,300,400],id:\.self) { d in Text("\(d) DPI").tag(d) }
                }.onChange(of:studio.dpi) { _ in if studio.current?.current == nil { studio.refresh() } }
                Toggle("自动纠正倒置文字行",isOn:$studio.orient)
                    .disabled(studio.method == .line || studio.method == .extract)
                if studio.method == .layout {
                    Toggle("保留页眉、页脚和页码", isOn: $studio.keepMargins)
                        .help("更改后请重新识别。脚注始终保留。")
                    #if CHEESE_VISION
                    if #available(macOS 26.0, *) {
                        Toggle("尝试系统版面增强", isOn: $studio.useVision)
                            .help("使用 Vision 提供额外版面信息。失败时仍按本地算法处理，文字始终由 Cheese 识别。")
                    }
                    #endif
                }
                Toggle("尝试校正标音",isOn:$studio.refine).disabled(studio.method == .extract)
                    .help("根据上下文将部分数字转成上标、冒号转成长音符。可在校对菜单中还原。")
            }.disabled(studio.locked).padding(16).controlSize(.regular)
        }.frame(maxHeight:.infinity).background(Color(nsColor:.controlBackgroundColor).opacity(0.58))
    }

    private func queueRow(_ job: Job) -> some View {
        let active = job.id == studio.selected
        return HStack(spacing:9) {
            Image(systemName: job.url.pathExtension.lowercased() == "pdf" ? "doc.richtext" : "photo")
                .font(.system(size:18)).foregroundStyle(.secondary)
            VStack(alignment:.leading,spacing:4) {
                Text(job.label).lineLimit(1).truncationMode(.middle).fontWeight(active ? .medium : .regular)
                if let error = job.error { Text(error).lineLimit(1).font(.caption).foregroundStyle(.red) }
                else {
                    Text(job.results.isEmpty ? "\(job.count) 页 · 待识别" : "已识别 \(job.results.count)/\(job.count) 页" + (job.hasChanges ? " · 已修改" : ""))
                        .foregroundStyle(.secondary).font(.caption)
                }
            }
            Spacer(minLength:0)
            if !studio.locked {
                Button { studio.remove(job.id) } label: {
                    Image(systemName:"xmark").font(.system(size:10)).foregroundStyle(.secondary)
                }.buttonStyle(.plain).help("从队列移除")
            }
        }.padding(.horizontal,10).frame(height:54)
            .background(RoundedRectangle(cornerRadius:8).fill(active ? gold.opacity(0.22) : .clear))
            .contentShape(Rectangle())
            .onTapGesture { if !studio.busy { studio.select(job.id) } }
            .help(job.url.path)
    }

    private var welcome: some View {
        VStack(spacing:0) {
            Spacer()
            VStack(spacing:17) {
                ZStack {
                    RoundedRectangle(cornerRadius:12).fill(gold.opacity(0.72)).frame(width:88,height:100).rotationEffect(.degrees(-9)).offset(x:-6,y:1)
                    RoundedRectangle(cornerRadius:12).fill(Color(nsColor:.textBackgroundColor)).frame(width:88,height:100)
                        .overlay(RoundedRectangle(cornerRadius:12).strokeBorder(Color.secondary.opacity(0.2)))
                        .shadow(color:.black.opacity(0.10),radius:5,y:2)
                    VStack(spacing:8) {
                        Text("音").font(.system(size:29,weight:.semibold,design:.serif))
                        Text("[in⁵⁵]").font(.custom("TimesNewRomanPSMT", size:21))
                    }
                }.padding(.bottom,8)
                Text("将图片或 PDF 拖到这里").font(.system(size:22,weight:.semibold))
                Text("识别方言用字、国际音标和声调，在原图旁逐行校对。")
                    .font(.body).foregroundStyle(.secondary)
                HStack(spacing:12) {
                    Button { studio.open() } label: { Label("选择文件",systemImage:"folder") }.buttonStyle(Primary())
                    Button("试读两页示例") { studio.demo(layout: false) }.controlSize(.large)
                    Button("试读图表样页") { studio.demo(layout: true) }.controlSize(.large)
                }.padding(.top,5)
            }.padding(.bottom,26)
            Spacer()
            Text("也可以按 ⇧⌘V 粘贴图片，或按 ⇧⌘S 框选截图。")
                .font(.callout).foregroundStyle(.secondary).padding(.bottom,24)
        }.frame(maxWidth:.infinity,maxHeight:.infinity)
            .background(Color(nsColor:.textBackgroundColor))
    }
}

private struct ProjectStar: View {
    var body: some View {
        Link(destination: projectHomepage) {
            HStack(spacing: 5) {
                Image(systemName: "star").accessibilityHidden(true)
                Text("给作者点个 Star")
                Image(systemName: "arrow.up.right").font(.caption).accessibilityHidden(true)
            }
        }
        .help("前往 GitHub 的 Chunliang-Li/cheese-ocr，在项目页右上角点 Star")
        .accessibilityHint("使用浏览器打开 GitHub 项目页")
    }
}

private struct OfficialAccount: View {
    let width: CGFloat
    private static let image = NSImage(contentsOf: resources.appendingPathComponent("author-wechat.png"))
    var body: some View {
        Group {
            if let image = Self.image {
                Image(nsImage: image).resizable().interpolation(.high).scaledToFit()
                    .accessibilityLabel("芝士语素周期表微信公众号二维码，使用微信扫一扫关注作者")
            } else {
                Text("请在微信中搜索公众号「芝士语素周期表」").foregroundStyle(.black)
            }
        }
        .frame(width: width, height: width * 1431 / 1074)
        .background(Color.white)
        .clipShape(RoundedRectangle(cornerRadius: 6))
        .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.secondary.opacity(0.24)))
    }
}

private struct Acknowledgements: View {
    @Environment(\.dismiss) private var dismiss
    let panel: AuthorPanel
    @State private var enlarged = false
    var body: some View {
        let showingPoster = panel == .follow || enlarged
        VStack(alignment: .leading, spacing: 18) {
            HStack {
                if !showingPoster { Image(systemName: "heart.fill").foregroundStyle(gold).accessibilityHidden(true) }
                Text(showingPoster ? "关注作者" : "贡献者与鸣谢").font(.title2.bold())
                Spacer()
                if enlarged { Button("返回鸣谢") { enlarged = false } }
                Button("关闭") { dismiss() }.keyboardShortcut(.cancelAction)
            }
            if showingPoster {
                OfficialAccount(width: 354)
            } else {
                HStack(alignment: .top, spacing: 24) {
                    credits.frame(width: 432, alignment: .leading)
                    Button { enlarged = true } label: {
                        VStack(spacing: 10) {
                            HStack {
                                Text("关注作者").fontWeight(.semibold)
                                Spacer()
                                Label("放大查看", systemImage: "arrow.up.left.and.arrow.down.right")
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                            OfficialAccount(width: 242)
                        }.frame(width: 242)
                    }.buttonStyle(.plain).help("放大查看公众号二维码")
                        .accessibilityLabel("关注作者，放大芝士语素周期表公众号二维码")
                }
            }
        }.padding(22).frame(width: showingPoster ? 398 : 742)
    }
    private var credits: some View {
        VStack(alignment: .leading, spacing: 16) {
            Grid(alignment: .topLeading, horizontalSpacing: 22, verticalSpacing: 14) {
                credit("项目作者", "Chunliang-Li", "语言学识别模型、训练材料与校对")
                credit("AI 协作", "DeepSeek、ChatGPT", "训练、开发与问题排查；Gemini 协助初步转写")
                credit("上游项目", "百度飞桨团队与社区", "PaddlePaddle、PaddleOCR、PaddleX")
                credit("运行与界面", "ONNX Runtime、SwiftUI、AppKit", "macOS 本地推理与原生界面")
            }
            Divider()
            Text("感谢《中国少数民族语言参考语法》系列作者、《语音学教程》的林焘、王理嘉两位老师，以及《全国汉语方言用字总表》的编纂者。")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 12) {
                ProjectStar().buttonStyle(.bordered).controlSize(.large)
                Text("在 GitHub 项目页右上角点 Star").font(.callout).foregroundStyle(.secondary)
            }
        }.textSelection(.enabled)
    }
    private func credit(_ role: String, _ names: String, _ work: String) -> some View {
        GridRow {
            Text(role).foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 2) {
                Text(names).fontWeight(.semibold)
                Text(work).font(.callout).foregroundStyle(.secondary)
            }
        }
    }
}
