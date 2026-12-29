// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import Foundation
import SwiftUI

private final class UpdateRequestPolicy: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let serverTrust = challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust
        completionHandler(serverTrust ? .performDefaultHandling : .cancelAuthenticationChallenge, nil)
    }
}

private enum UpdateSource {
    private static let manifest = URL(string: "https://raw.githubusercontent.com/Chunliang-Li/cheese-ocr-updates/main/manifest.json")!
    private static let api = URL(string: "https://api.github.com/repos/Chunliang-Li/cheese-ocr-updates/contents/manifest.json?ref=main")!
    static let releases = URL(string: "https://github.com/Chunliang-Li/cheese-ocr-updates/releases")!
    private static let limit = 64 * 1024

    static func fetch(viaAPI: Bool) async throws -> [Component: ComponentRelease] {
        let endpoint = viaAPI ? api : manifest
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 12
        config.timeoutIntervalForResource = 12
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.urlCache = nil
        config.urlCredentialStorage = nil
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        let policy = UpdateRequestPolicy()
        let session = URLSession(configuration: config, delegate: policy, delegateQueue: nil)
        defer { session.invalidateAndCancel() }

        return try await withTaskCancellationHandler(operation: {
            try Task.checkCancellation()
            var request = URLRequest(url: endpoint, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 12)
            request.httpMethod = "GET"
            request.httpShouldHandleCookies = false
            request.setValue("cheese-ocr", forHTTPHeaderField: "User-Agent")
            request.setValue("*", forHTTPHeaderField: "Accept-Language")
            request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
            if viaAPI { request.setValue("application/vnd.github.raw+json", forHTTPHeaderField: "Accept") }
            let (bytes, response) = try await session.bytes(for: request, delegate: policy)
            guard let http = response as? HTTPURLResponse, http.url == endpoint, http.statusCode == 200
            else { throw UpdateError.response }
            guard http.expectedContentLength <= Int64(limit) else { throw UpdateError.tooLarge }
            var data = Data()
            for try await byte in bytes {
                guard data.count < limit else { throw UpdateError.tooLarge }
                data.append(byte)
            }
            try Task.checkCancellation()
            do { return try JSONDecoder().decode(UpdateManifest.self, from: data).latest }
            catch { throw UpdateError.manifest }
        }, onCancel: { session.invalidateAndCancel() })
    }
}

@MainActor final class ComponentUpdates: ObservableObject {
    static let shared = ComponentUpdates()
    enum Panel: String, Identifiable {
        case permission, results
        var id: String { rawValue }
    }

    private enum Mode: String { case manual, automatic }
    private static let preferenceKey = "cheese-ocr.componentUpdateMode"
    @Published private var preference: Mode?
    @Published private var running: Mode?
    @Published var panel: Panel?
    @Published fileprivate var installed: [Component: ReleaseVersion] = [:]
    @Published fileprivate var releases: [Component: ComponentRelease] = [:]
    @Published fileprivate var failure: String?
    @Published fileprivate var apiRetry = false
    @Published fileprivate var baseline = false
    @Published fileprivate var viaAPI = false
    @Published fileprivate var checkedAt: Date?
    private var request: Task<Void, Never>?
    private var launched = false

    private init() {
        if let value = UserDefaults.standard.string(forKey: Self.preferenceKey) {
            preference = Mode(rawValue: value)
        }
    }

    var automatic: Bool { preference == .automatic }
    var checking: Bool { running != nil }
    var updateCount: Int {
        releases.filter { item in
            guard let local = installed[item.key] else { return false }
            return item.value.version > local
        }.count
    }

    // Called by the application delegate, never by a view appearing or a window reopening.
    func didLaunch() {
        guard !launched else { return }
        launched = true
        if preference == nil { panel = .permission }
        else if automatic { begin(.automatic) }
    }

    func setAutomatic(_ enabled: Bool) {
        let choice: Mode = enabled ? .automatic : .manual
        guard choice != preference else { return }
        UserDefaults.standard.set(choice.rawValue, forKey: Self.preferenceKey)
        preference = choice
        if panel == .permission { panel = nil }
        if enabled && launched { begin(.automatic) }
        if !enabled && running == .automatic {
            cancel()
            failure = "自动检测已取消。你可以手动重试。"
        }
    }

    func checkManually(retry: Bool = false) {
        guard preference != nil else { return }
        panel = .results
        begin(.manual, useAPI: retry && apiRetry)
    }

    func panelClosed() {
        if preference == nil { setAutomatic(false) }
        // Accepting the permission sheet dismisses it while the automatic check starts.
        if running == .manual { cancel() }
    }

    func willTerminate() {
        if preference == nil { setAutomatic(false) }
        cancel()
    }

    private func cancel() {
        request?.cancel()
        request = nil
        running = nil
    }

    private func begin(_ mode: Mode, useAPI: Bool = false) {
        // A retry is always explicit; a single check issues exactly one GET.
        guard !checking, mode == .manual || automatic else { return }
        running = mode
        failure = nil; checkedAt = nil; apiRetry = false
        baseline = false; viaAPI = useAPI
        installed = [:]
        releases = [:]
        request = Task {
            do {
                try Task.checkCancellation()
                let app = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
                let local = try await installedVersions(appVersion: app, directory: resources)
                try Task.checkCancellation()
                self.installed = local.versions
                self.baseline = local.baseline
                let latest = try await UpdateSource.fetch(viaAPI: useAPI)
                try Task.checkCancellation()
                self.releases = latest
                self.checkedAt = Date()
            } catch {
                guard !Task.isCancelled else { return }
                if let issue = error as? UpdateError {
                    self.failure = issue.message
                    if case .response = issue { self.apiRetry = !useAPI }
                } else {
                    self.apiRetry = !useAPI
                    self.failure = (error as? URLError)?.code == .timedOut
                        ? "连接 GitHub 超时，请检查网络后重试。" : "无法连接 GitHub，请检查网络后重试。"
                }
            }
            self.running = nil
            self.request = nil
        }
    }
}

private let updatePrivacy = "检测时只从 GitHub 读取公开清单。GitHub 可看到你的 IP 地址等连接信息。版本在本机比对，不发送文档、识别结果、设备标识、账户凭据或本机版本，也不下载或安装更新。"

@MainActor struct UpdatePermission: View {
    @ObservedObject var updates: ComponentUpdates

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Text("是否允许自动检测更新？").font(.title2.bold())
                Spacer()
                Button { updates.setAutomatic(false) } label: {
                    Image(systemName: "xmark").frame(width: 20, height: 20)
                }.buttonStyle(.borderless).keyboardShortcut(.cancelAction)
                    .accessibilityLabel("关闭并仅手动检测")
            }
            Text("考虑到有些用户不希望程序随时联网，默认只在你点击「检测更新」时联网。开启后，现在和以后每次启动时各检查一次，运行期间不会定时联网。")
            Text(updatePrivacy).fixedSize(horizontal: false, vertical: true)
            Text("你可以随时在「设置」中更改选择。").foregroundStyle(.secondary)
            HStack(spacing: 12) {
                Spacer()
                Button("开启自动检测") { updates.setAutomatic(true) }
                Button("仅手动检测") { updates.setAutomatic(false) }.keyboardShortcut(.defaultAction)
            }
        }.padding(24).frame(width: 480).fixedSize(horizontal: false, vertical: true)
    }
}

@MainActor struct ComponentUpdateSettings: View {
    @ObservedObject var updates: ComponentUpdates

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("组件更新").font(.headline)
            Toggle("启动时自动检测更新", isOn: Binding(get: { updates.automatic }, set: { updates.setAutomatic($0) }))
            Text("开启后立即检测一次，以后每次启动时检测一次，运行期间不会定时联网。关闭后会取消正在进行的自动检测，仍可在「帮助」菜单中手动检测。")
            if updates.checking {
                Text("正在检测组件版本…")
            } else if let failure = updates.failure {
                Text(failure + " 可在“帮助”菜单中手动检测。").foregroundStyle(.secondary)
            } else if let time = updates.checkedAt {
                Text("上次检测：\(time.formatted(date: .omitted, time: .shortened))，\(updates.updateCount) 项更新。")
            }
            Text(updatePrivacy).font(.callout).foregroundStyle(.secondary)
        }.padding(24).frame(width: 460).fixedSize(horizontal: false, vertical: true)
    }
}

@MainActor struct ComponentUpdateResults: View {
    @ObservedObject var updates: ComponentUpdates
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var summary: String {
        if updates.checking { return "正在从 GitHub 检测更新…" }
        if let message = updates.failure { return "检测失败：" + message }
        let count = updates.releases.count
        if count == 0 { return "暂无适用于这台 Mac 的组件发布。" }
        if updates.updateCount == 0 { return "\(count) 项有适用发布，未发现更高版本。" }
        return "\(count) 项有适用发布，\(updates.updateCount) 项有更新。"
    }

    private func status(_ component: Component) -> String {
        if updates.checking { return "检测中…" }
        guard updates.failure == nil, let local = updates.installed[component],
              let engine = updates.installed[.engine] else { return "未能核对" }
        guard let release = updates.releases[component] else { return "无适用发布" }
        if local == release.version { return "已是最新版" }
        if local > release.version { return "本地较新" }
        if engine < release.minEngine { return "需先升级引擎\n至少 " + release.minEngine.text }
        return "有更新"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Text("组件更新").font(.title2.bold())
                Spacer()
                Text("macOS arm64（CPU）· 前端预览 2").foregroundStyle(.secondary)
            }
            HStack(spacing: 8) {
                if updates.checking && !reduceMotion { ProgressView().controlSize(.small).accessibilityHidden(true) }
                if updates.failure != nil { Image(systemName: "exclamationmark.triangle").accessibilityHidden(true) }
                Text(summary).fontWeight(.medium)
                Spacer()
                if let time = updates.checkedAt {
                    Text("检测完成 · " + (updates.viaAPI ? "GitHub API" : "GitHub") + " · " + time.formatted(date: .omitted, time: .shortened))
                        .font(.callout).foregroundStyle(.secondary)
                }
            }.frame(minHeight: 20)
            Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 10) {
                GridRow {
                    Text("组件").frame(minWidth: 120, alignment: .leading)
                    Text("本机版本").frame(minWidth: 152, alignment: .leading)
                    Text("最新发布").frame(minWidth: 152, alignment: .leading)
                    Text("状态").frame(maxWidth: .infinity, alignment: .leading)
                }.font(.callout).foregroundStyle(.secondary)
                Divider().gridCellUnsizedAxes(.horizontal)
                ForEach(Component.allCases, id: \.self) { component in
                    GridRow {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(component.title).fontWeight(.medium)
                            if component == .model { Text("Cheese-ocr-V1").font(.callout).foregroundStyle(.secondary) }
                        }.frame(minHeight: 36)
                        Text(updates.installed[component]?.text ?? "—").monospacedDigit()
                            .accessibilityLabel("本机版本：" + (updates.installed[component]?.text ?? "未知"))
                        Text(updates.releases[component]?.version.text ?? "—").monospacedDigit()
                            .accessibilityLabel("最新发布：" + (updates.releases[component]?.version.text ?? "暂无"))
                        Text(status(component)).fixedSize(horizontal: false, vertical: true)
                    }.accessibilityElement(children: .combine)
                }
            }
            Divider()
            if updates.baseline {
                Text("未附独立版本表，除界面外按 v1.0.0 整包基线比较。").font(.callout).foregroundStyle(.secondary)
            }
            Text(updatePrivacy).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 12) {
                Link(destination: UpdateSource.releases) {
                    Label("查看 GitHub 发布", systemImage: "arrow.up.right.square")
                }.accessibilityHint("用浏览器打开组件发布页")
                Spacer()
                Button(updates.apiRetry ? "改用 GitHub API 重试" : (updates.failure == nil ? "重新检测" : "重试")) {
                    updates.checkManually(retry: true)
                }.disabled(updates.checking)
                Button("关闭") { updates.panel = nil }.keyboardShortcut(.cancelAction)
            }
        }.padding(24).frame(width: 748).fixedSize(horizontal: false, vertical: true)
    }
}
