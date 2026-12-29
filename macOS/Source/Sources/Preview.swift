// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import SwiftUI

struct OriginalPane: View {
    @ObservedObject var studio: Studio
    let job: Job
    private var zoom: CGFloat { studio.pageZoom }
    @State private var hovering: Int?
    @State private var jump = ""
    @FocusState private var jumping: Bool
    private func zoomTo(_ factor: CGFloat) {
        studio.pageZoom = min(6, max(0.5, factor))
    }
    var body: some View {
        VStack(spacing:0) {
            HStack(spacing:12) {
                Text("原图").fontWeight(.semibold)
                Spacer()
                Button { studio.showBoxes.toggle() } label: {
                    Image(systemName:studio.showBoxes ? "text.viewfinder" : "viewfinder")
                }.help("显示或隐藏文字行框").disabled(job.current?.original.boxes.isEmpty ?? true)
                Divider().frame(height:14)
                Button { zoomTo(zoom / 1.25) } label: { Image(systemName:"minus.magnifyingglass") }.help("缩小")
                Button { zoomTo(1) } label: {
                    Text(zoom == 1 ? "适合" : "\(Int(zoom*100))%").monospacedDigit().frame(minWidth:35)
                }.help("适合窗口").keyboardShortcut("0")
                Button { zoomTo(zoom*1.25) } label: { Image(systemName:"plus.magnifyingglass") }.help("放大")
            }.buttonStyle(.plain).padding(.horizontal,15).frame(height:44)
            Divider()
            ZStack {
                Color(nsColor: .underPageBackgroundColor).opacity(0.52)
                if let image = studio.preview {
                    let size = CGSize(width: image.width, height: image.height)
                    PageSurface(studio: studio, size: size, layer: false) { scale in
                        ZStack(alignment: .topLeading) {
                            Image(decorative: image, scale: 1).resizable()
                                .frame(width: size.width * scale, height: size.height * scale)
                                .shadow(color: .black.opacity(0.15), radius: 4, y: 2)
                            if studio.showBoxes, let result = job.current {
                                ForEach(Array(result.original.boxes.enumerated()), id: \.offset) { idx, rect in
                                    let active = studio.selectedRow == idx || hovering == idx
                                    let detectedLayout = result.original.layout
                                    let accent = layoutAccent(detectedLayout?.kind(at: idx))
                                    Rectangle().fill(accent.opacity(active ? 0.24 : 0.001))
                                        .overlay(Rectangle().stroke(accent.opacity(active ? 0.85 : 0.23), lineWidth: active ? 1.3 : 0.6))
                                        .frame(width: rect.width * scale, height: rect.height * scale)
                                        .contentShape(Rectangle())
                                        .onHover { inside in
                                            if inside { hovering = idx } else if hovering == idx { hovering = nil }
                                        }
                                        .onTapGesture {
                                            if result.hasMatchingLines { studio.editRow(idx) }
                                            else { studio.showLineLayer = false }
                                        }
                                        .help(detectedLayout?.name(at: idx) ?? "文字行")
                                        .offset(x: rect.minX * scale, y: rect.minY * scale)
                                }
                            }
                        }
                    }
                } else if studio.loading { ProgressView().controlSize(.small) }
                else { Text("无法预览此页").foregroundStyle(.secondary) }
            }
            Divider()
            HStack(spacing:10) {
                Button { studio.move(-1) } label: { Image(systemName:"chevron.left") }
                    .disabled(job.page <= 1 || studio.busy).keyboardShortcut("[")
                TextField("",text:$jump).multilineTextAlignment(.center).frame(width:48)
                    .focused($jumping).disabled(studio.busy)
                    .onAppear { jump = String(job.page) }
                    .onChange(of: job.page) { jump = String($0) }
                    .onChange(of: jumping) { if !$0 { jump = String(job.page) } }
                    .onSubmit {
                        if let page = Int(jump), page > 0, page <= job.count { studio.select(job.id, page:page) }
                        else { jump = String(job.page) }
                        jumping = false
                    }
                Text("/  \(job.count)").foregroundStyle(.secondary)
                Button { studio.move(1) } label: { Image(systemName:"chevron.right") }
                    .disabled(job.page >= job.count || studio.busy).keyboardShortcut("]")
                Spacer()
                if let p = studio.preview { Text("\(p.width) × \(p.height) px").monospacedDigit().foregroundStyle(.secondary) }
            }.buttonStyle(.plain).padding(.horizontal,14).frame(height:41).font(.callout)
        }
    }
}

struct ProofPane: View {
    @ObservedObject var studio: Studio
    let job: Job
    var body: some View {
        let projection = job.current.flatMap { ProofProjection(page: $0, image: studio.preview) }
        let showing = studio.showLineLayer && projection != nil
        VStack(spacing:0) {
            HStack(spacing:9) {
                Text(showing ? "逐行原文" : "文字校对").fontWeight(.semibold)
                if job.current?.dirty == true { Circle().fill(.orange).frame(width:6,height:6).help("有未导出的修改") }
                Spacer()
                if !showing {
                    Button { studio.fontSize = max(12,studio.fontSize-2) } label: { Image(systemName:"textformat.size.smaller") }.help("减小字号")
                    Button { studio.fontSize = min(40,studio.fontSize+2) } label: { Image(systemName:"textformat.size.larger") }.help("增大字号")
                }
                if projection != nil {
                    Button(showing ? "编辑" : "原位预览") {
                        studio.unicode = ""
                        studio.showLineLayer = !showing
                    }.help(showing ? "编辑本页文字，也可以直接点击对应行" : "按原图位置显示校订文字")
                }
                Divider().frame(height:14)
                Button { studio.copy(all:false) } label: { Label("复制",systemImage:"doc.on.doc") }
                    .help("复制当前页").disabled(job.current?.text.isEmpty ?? true)
                Menu {
                    Button("复制整份文档") { studio.copy(all:true) }.disabled(job.done.isEmpty)
                    Button("导出当前页为 TXT…") { studio.export("txt",one:true) }.disabled(job.current == nil)
                    Button("导出当前页为 Markdown…") { studio.export("md",one:true) }.disabled(job.current == nil)
                    Button("导出当前页为 Word (.docx)…") { studio.export("docx",one:true) }.disabled(job.current == nil)
                    Divider()
                    Button("尝试校正音标和调号") { studio.resetText(refined:true) }.disabled(job.current == nil)
                    Button("还原本页识别原文") { studio.resetText(refined:false) }.disabled(job.current == nil)
                    Divider()
                    if job.count > 1 {
                        Button("按所选页码重新识别") { studio.start(only: job.id, rerunRange: true) }
                    }
                    Button("重新识别本页") { studio.start(only:job.id,redo:true) }
                } label: { Image(systemName:"ellipsis.circle") }.menuStyle(.borderlessButton)
                    .menuIndicator(.hidden).fixedSize().disabled(studio.locked)
            }.buttonStyle(.plain).padding(.horizontal,15).frame(height:44)
            Divider()
            if let r = job.current {
                ZStack {
                    ProofEditor(studio:studio,jobID:job.id,page:job.page,value:r.text,fontSize:studio.fontSize,
                                focusToken:studio.focusToken,focusRow:studio.selectedRow,enabled:!studio.locked,
                                visible: !showing)
                        .id("\(job.id)-\(job.page)")
                        .opacity(showing ? 0 : 1).allowsHitTesting(!showing).accessibilityHidden(showing)
                    if showing, let projection {
                        ProofPaper(studio: studio, page: projection)
                    }
                    if r.text.isEmpty {
                        Text("本页没有文字，可手动输入或换用其他模式。").font(.callout)
                            .foregroundStyle(.secondary).allowsHitTesting(false)
                    }
                }
            } else {
                VStack(spacing:14) {
                    if studio.busy { ProgressView().controlSize(.small) }
                    else { Image(systemName:"text.alignleft").font(.system(size:25,weight:.light)) }
                    Text(studio.busy ? "正在处理文档" : "此页尚未识别").font(.headline)
                    if !studio.busy {
                        Button("只识别这一页") { studio.start(only:job.id,redo:true) }
                            .disabled(studio.locked)
                    }
                }.foregroundStyle(.secondary).frame(maxWidth:.infinity,maxHeight:.infinity)
                    .background(Color(nsColor:.textBackgroundColor))
            }
            Divider()
            HStack {
                if studio.unicode.isEmpty {
                    if let r = job.current {
                        Text("\(r.original.lines.count) 行  ·  \(r.text.count) 字符")
                        Spacer()
                    }
                    if let result = job.current, projection == nil, !result.text.isEmpty, !studio.loading {
                        Text(result.hasMatchingLines ? "缺少可对齐的坐标" : "行数已变，使用文本编辑").lineLimit(1)
                    } else if let layout = job.current?.original.layout {
                        Text(layout.summary).lineLimit(1).help("紫色为标题，蓝色为表格，青色为插图或题注，粉色为脚注或文献。表格列用 Tab 分隔。若提示表格需核对，表示相应的模型格网未被采纳，请对照原图。")
                    } else {
                        Text(showing ? "点文字校订" : "选中文字查看码位")
                    }
                } else {
                    Text(studio.unicode).font(.system(size:11,design:.monospaced)).textSelection(.enabled).lineLimit(1)
                    Spacer()
                }
            }.font(.caption).foregroundStyle(.secondary).padding(.horizontal,14).frame(height:41)
        }
    }
}

private func layoutAccent(_ kind: String?) -> Color {
    switch kind {
    case "title", "heading": return .purple
    case "table": return .blue
    case "figure", "caption": return .teal
    case "footnote", "reference": return .pink
    case "header", "footer", "pageNumber": return .gray
    default: return .orange
    }
}
