import Foundation

func chunk(_ key: String, _ body: Data) -> Data {
    var result = Data(key.utf8)
    var length = UInt32(body.count + 8).bigEndian
    withUnsafeBytes(of: &length) { result.append(contentsOf: $0) }
    result.append(body)
    return result
}

var all = Data()
for (key, size, suffix) in [("icp4",16,""),("icp5",32,""),("ic07",128,""),("ic08",256,""),("ic09",512,""),
                           ("ic11",16,"@2x"),("ic12",32,"@2x"),("ic13",128,"@2x"),("ic14",256,"@2x"),("ic10",512,"@2x")] {
    let name = CommandLine.arguments[2] + "/icon_\(size)x\(size)\(suffix).png"
    all.append(chunk(key, try Data(contentsOf: URL(fileURLWithPath: name))))
}
try chunk("icns", all).write(to:URL(fileURLWithPath: CommandLine.arguments[1]))
