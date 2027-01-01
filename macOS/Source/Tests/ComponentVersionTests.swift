// SPDX-License-Identifier: AGPL-3.0-only
import Foundation

@main struct ComponentVersionTests {
    static func main() async throws {
        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try fm.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? fm.removeItem(at: dir) }
        let file = dir.appendingPathComponent("component-versions.json")
        let start = try await installedVersions(appVersion: "1.1.0", directory: dir)
        precondition(start.baseline && start.versions.count == 4 && start.versions[.layout]?.text == "1.0.0")
        precondition(start.versions[.frontend]?.text == "1.1.0" && start.versions[.engine]?.text == "1.0.0")
        let valid = #"{"engine":"1.0.1","model":"1.1.0","layout":"1.2.0"}"#
        try Data(valid.utf8).write(to: file)
        let installed = try await installedVersions(appVersion: "1.1.0", directory: dir)
        precondition(!installed.baseline && installed.versions[.model]?.text == "1.1.0")
        for invalid in ["{}", valid + String(repeating: " ", count: 4100)] {
            try Data(invalid.utf8).write(to: file)
            do {
                _ = try await installedVersions(appVersion: "1.1.0", directory: dir)
                preconditionFailure("Broken metadata must not become a baseline")
            } catch UpdateError.localVersions { }
        }
        for v in ["1", "1.0", "01.0.0", "1.0.1-beta", "1.1000000.1", "1.0.1\n", "+1.0.0"] {
            precondition((try? ReleaseVersion(v)) == nil)
        }
        let decoder = JSONDecoder()
        let empty = #"{"schema_version":1,"project":"Chunliang-Li/cheese-ocr","channel":"stable","full_release":{"tag":"v1.0.0","url":"https://github.com/Chunliang-Li/cheese-ocr/releases/tag/v1.0.0"},"updates":[]}"#
        let baseline = try decoder.decode(UpdateManifest.self, from: Data(empty.utf8))
        precondition(baseline.latest.isEmpty)
        let fixture = #"{"schema_version":1,"project":"Chunliang-Li/cheese-ocr","channel":"stable","updates":[{"component":"frontend","platform":"windows-x64","version":"9.0.0"},{"component":"frontend","platform":"macos-arm64","version":"1.1.1"},{"component":"engine","platform":"all","version":"0.8.9"},{"component":"model","platform":"all","version":"2.9.9"},{"component":"model","platform":"macos-arm64","variant":"cpu","version":"2.10.0","min_engine":"1.5.0"},{"component":"model","platform":"all","variant":"gpu","version":"8.0.0"},{"component":"model","platform":"all","version":"2.10.0","min_engine":"1.1.0"}]}"#
        let latest = try decoder.decode(UpdateManifest.self, from: Data(fixture.utf8)).latest
        precondition(latest.count == 3 && latest[.frontend]?.version.text == "1.1.1")
        precondition(latest[.frontend]!.version > installed.versions[.frontend]!)
        let older = try ReleaseVersion("1.0.9")
        precondition(older < installed.versions[.frontend]!)
        precondition(latest[.model]?.version.text == "2.10.0" && latest[.model]?.minEngine.text == "1.5.0")
        precondition(latest[.model]!.minEngine > installed.versions[.engine]!)
        for bad in [fixture.replacingOccurrences(of: "stable", with: "preview"),
                    fixture.replacingOccurrences(of: "2.10.0", with: "01.0.0"),
                    fixture.replacingOccurrences(of: "macos-arm64", with: "")] {
            precondition((try? decoder.decode(UpdateManifest.self, from: Data(bad.utf8))) == nil)
        }
        print("Component version tests passed (offline)")
    }
}
