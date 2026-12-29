// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
// Run with swift RenderSamples.swift [output folder]. Coordinates are original
// pixels measured rightward/downward from the upper-left page corner.
import Foundation
import CoreGraphics
import CoreText
import ImageIO

let folder = URL(fileURLWithPath: CommandLine.arguments.dropFirst().first ?? ".", isDirectory: true)
try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
let width = 1600, height = 1560
let x0 = 112, y0 = 264, dx = 344
let columns = ["例字 Character", "拼音 Pinyin", "音值 IPA", "声调 Tone"]
let sounds = [
    ["妈", "mā", "[ma⁵⁵]", "阴平（55）"],
    ["麻", "má", "[ma³⁵]", "阳平（35）"],
    ["马", "mǎ", "[ma²¹⁴]", "上声（214）"],
    ["骂", "mà", "[ma⁵¹]", "去声（51）"],
    ["八", "bā", "[pa⁵⁵]", "阴平（55）"],
    ["拔", "bá", "[pa³⁵]", "阳平（35）"],
    ["把", "bǎ", "[pa²¹⁴]", "上声（214）"],
    ["爸", "bà", "[pa⁵¹]", "去声（51）"]
]
func label(_ value: String, centerX: Int, centerY: Int, fontSize: CGFloat, bold: Bool = false,
           maxWidth: CGFloat, on ctx: CGContext) {
    let chinese = CTFontCreateWithName((bold ? "PingFangSC-Semibold" : "STSongti-SC-Regular") as CFString, fontSize, nil)
    let roman = CTFontCreateWithName((bold ? "TimesNewRomanPS-BoldMT" : "TimesNewRomanPSMT") as CFString, fontSize * 1.07, nil)
    let key = NSAttributedString.Key(kCTFontAttributeName as String)
    let attributed = NSMutableAttributedString(string: value, attributes: [key:chinese])
    var n = 0
    for c in value {
        let length = c.utf16.count, code = c.unicodeScalars.first!.value
        if code < 0x3000 {
            attributed.addAttribute(key, value: roman, range: NSRange(location:n, length:length))
        }
        n += length
    }
    let line = CTLineCreateWithAttributedString(attributed)
    let bounds = CTLineGetBoundsWithOptions(line, .useGlyphPathBounds)
    let scale = min(1, maxWidth / bounds.width)
    ctx.saveGState()
    ctx.translateBy(x: CGFloat(centerX)-bounds.midX*scale, y: CGFloat(height-centerY)-bounds.midY*scale)
    ctx.scaleBy(x:scale, y:scale)
    ctx.textMatrix = .identity
    ctx.textPosition = .zero
    CTLineDraw(line,ctx)
    ctx.restoreGState()
}
func render(_ ruled: Bool) throws {
    let name = ruled ? "wired" : "wireless"
    let ctx = CGContext(data:nil, width:width, height:height, bitsPerComponent:8, bytesPerRow:0,
                        space:CGColorSpaceCreateDeviceRGB(), bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
    ctx.setFillColor(gray:1,alpha:1)
    ctx.fill(CGRect(x:0,y:0,width:width,height:height))
    ctx.setFillColor(gray:0.06,alpha:1)
    label("普通话单字调",centerX:800,centerY:99,fontSize:61,bold:true,maxWidth:1380,on:ctx)
    label(ruled ? "表 2　声母与单字调的组合" : "表 1　汉字与读音对照",
          centerX:800,centerY:205,fontSize:39,maxWidth:1380,on:ctx)
    let rows = (ruled ? [["汉字与拼音", "", "语音记录", ""]] : []) + [columns] + sounds
    let dy = ruled ? 110 : 120
    let xs = (0...columns.count).map { x0 + $0*dx }
    let ys = (0...rows.count).map { y0 + $0*dy }
    let right = xs.last!, bottom = ys.last!
    if ruled {
        let thick = 4
        for y in ys {
            ctx.fill(CGRect(x:x0-thick/2, y:height-y-thick/2, width:right-x0+thick,height:thick))
        }
        for (j,x) in xs.enumerated() {
            let top = j%2 == 0 ? y0 : y0+dy
            ctx.fill(CGRect(x:x-thick/2, y:height-bottom-thick/2, width:thick,height:bottom-top+thick))
        }
    }
    for (i,row) in rows.enumerated() {
        for (j,value) in row.enumerated() where !value.isEmpty {
            let span = ruled && i==0 ? 2 : 1
            let header = i<(ruled ? 2 : 1)
            label(value,centerX:xs[j]+dx*span/2,centerY:ys[i]+dy/2,fontSize:header ? 38 : 47,
                  bold:header,maxWidth:CGFloat(dx*span-30),on:ctx)
        }
    }
    label("注　调值采用五度标记法，表中记录单字独读时的声调。", centerX:800,centerY:1447,
          fontSize:32,maxWidth:1376,on:ctx)
    let dst = CGImageDestinationCreateWithURL(folder.appendingPathComponent(name+".png") as CFURL,
                                               "public.png" as CFString,1,nil)!
    CGImageDestinationAddImage(dst,ctx.makeImage()!,nil)
    precondition(CGImageDestinationFinalize(dst))
    let info: [String:Any] = [
        "image":name+".png", "size":[width,height], "ruled":ruled,
        "coordinateSystem":"top left, pixels, rectangle [x,y,width,height]",
        "gridBox":[x0,y0,right-x0,bottom-y0],
        "inkEnvelope":ruled ? [x0-2,y0-2,right-x0+4,bottom-y0+4] : [],
        "gridX":xs, "gridY":ys, "strokeWidth":ruled ? 4 : 0,
        "mergedCellsRowColRowSpanColSpan":ruled ? [[0,0,1,2],[0,2,1,2]] : [],
        "rows":rows.count, "cols":columns.count, "expected":rows
    ]
    try JSONSerialization.data(withJSONObject: info,options:[.prettyPrinted,.sortedKeys])
        .write(to:folder.appendingPathComponent(name+".json"))
    print(name,info["gridBox"]!,rows.count,"rows,",columns.count,"columns")
}
try render(false)
try render(true)
