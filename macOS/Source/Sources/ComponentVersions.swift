// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import Foundation

// Pure version policy and local metadata. No network, UI or application singleton.
enum Component: String, CaseIterable {
    case frontend, engine, model, layout

    var title: String {
        switch self {
        case .frontend: return "界面"
        case .engine: return "识别引擎"
        case .model: return "文字识别模型"
        case .layout: return "版面与表格"
        }
    }
}

enum UpdateError: Error {
    case localVersions, manifest, response, tooLarge

    var message: String {
        switch self {
        case .localVersions: return "无法读取本机版本。请检查应用版本和随包的组件版本文件。"
        case .manifest: return "GitHub 上的更新清单格式不正确，请稍后重试。"
        case .response: return "未能从 GitHub 读取更新清单，请稍后重试。"
        case .tooLarge: return "更新清单超过 64 KiB，已停止读取。"
        }
    }
}

struct ReleaseVersion: Comparable {
    let text: String
    private let parts: [Int]

    init(_ text: String) throws {
        // Require an exact decimal round trip: no signs, leading zeroes, spaces or suffixes.
        guard (5...20).contains(text.utf8.count) else { throw UpdateError.manifest }
        let parts = text.split(separator: ".", omittingEmptySubsequences: false).compactMap { Int($0) }
        guard parts.count == 3, parts.allSatisfy({ (0...999999).contains($0) }),
              parts.map({ String($0) }).joined(separator: ".") == text else { throw UpdateError.manifest }
        self.text = text
        self.parts = parts
    }

    static func < (lhs: Self, rhs: Self) -> Bool {
        lhs.parts.lexicographicallyPrecedes(rhs.parts)
    }
}

func installedVersions(appVersion: String?, directory: URL) async throws -> (versions: [Component: ReleaseVersion], baseline: Bool) {
    do {
        guard let app = appVersion else { throw UpdateError.localVersions }
        let file = directory.appendingPathComponent("component-versions.json")
        let values: [String: String]
        let baseline = try !FileManager.default.contentsOfDirectory(atPath: directory.path).contains(file.lastPathComponent)
        if baseline {
            values = ["engine": "1.0.0", "model": "1.0.0", "layout": "1.0.0"]
        } else {
            let info = try file.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey])
            guard info.isRegularFile == true, info.isSymbolicLink != true,
                  let length = info.fileSize, length <= 4096 else { throw UpdateError.localVersions }
            let reader = try FileHandle(forReadingFrom: file)
            defer { try? reader.close() }
            let data = try reader.read(upToCount: 4097) ?? Data()
            guard data.count == length else { throw UpdateError.localVersions }
            values = try JSONDecoder().decode([String: String].self, from: data)
        }
        var versions: [Component: ReleaseVersion] = [.frontend: try ReleaseVersion(app)]
        for component in [Component.engine, .model, .layout] {
            guard let text = values[component.rawValue] else { throw UpdateError.localVersions }
            versions[component] = try ReleaseVersion(text)
        }
        return (versions, baseline)
    } catch { throw UpdateError.localVersions }
}

struct ComponentRelease {
    let version: ReleaseVersion
    let minEngine: ReleaseVersion
}

struct UpdateManifest: Decodable {
    // full_release describes the complete app. No URLs or notices from the feed enter the UI.
    private enum Header: String, CodingKey { case schema_version, project, channel, updates }
    private enum Field: String, CodingKey { case component, platform, variant, version, min_engine }
    let latest: [Component: ComponentRelease]

    init(from decoder: Decoder) throws {
        let root = try decoder.container(keyedBy: Header.self)
        guard try root.decode(Int.self, forKey: .schema_version) == 1,
              try root.decode(String.self, forKey: .project) == "Chunliang-Li/cheese-ocr",
              try root.decode(String.self, forKey: .channel) == "stable" else { throw UpdateError.manifest }
        var updates = try root.nestedUnkeyedContainer(forKey: .updates)
        var best: [Component: ComponentRelease] = [:]
        while !updates.isAtEnd {
            let item = try updates.nestedContainer(keyedBy: Field.self)
            let key = try item.decode(String.self, forKey: .component)
            guard !key.isEmpty else { throw UpdateError.manifest }
            guard let component = Component(rawValue: key) else { continue }
            let platform = try item.decode(String.self, forKey: .platform)
            guard !platform.isEmpty else { throw UpdateError.manifest }
            guard platform == "macos-arm64" || platform == "all" else { continue }
            let variant = item.contains(.variant) ? try item.decode(String.self, forKey: .variant) : "all"
            guard !variant.isEmpty else { throw UpdateError.manifest }
            guard variant == "cpu" || variant == "all" else { continue }

            let version = try ReleaseVersion(item.decode(String.self, forKey: .version))
            let minimum = item.contains(.min_engine) ? try item.decode(String.self, forKey: .min_engine) : "0.0.0"
            let minEngine = try ReleaseVersion(minimum)
            if let old = best[component], old.version > version || (old.version == version && old.minEngine >= minEngine) {
                continue
            }
            best[component] = ComponentRelease(version: version, minEngine: minEngine)
        }
        latest = best
    }
}
