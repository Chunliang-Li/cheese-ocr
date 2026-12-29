// Dedicated CLI target, deliberately built without SwiftUI.
import Foundation
@main enum CommandLineApp {
    static func main() {
        let location = URL(fileURLWithPath: CommandLine.arguments[0]).standardizedFileURL.resolvingSymlinksInPath()
        let contents = location.deletingLastPathComponent().deletingLastPathComponent()
        var args = Array(CommandLine.arguments.dropFirst())
        if args.first == "--cli" { args.removeFirst() }
        exit(CLI.run(args, models:contents.appendingPathComponent("Resources/Models")))
    }
}
