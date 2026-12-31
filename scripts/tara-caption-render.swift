import CoreGraphics
import CoreText
import Foundation
import ImageIO
import UniformTypeIdentifiers

// Render one shaped caption word to a transparent PNG with CoreText.
// macOS CoreText shapes Devanagari conjuncts/matras correctly, so Tara
// needs no libraqm/uharfbuzz install when Pillow lacks RAQM.
// Usage: tara-caption-render <text> <size> <r> <g> <b> <output.png> [font.ttf]
func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(2)
}

let args = CommandLine.arguments
guard args.count >= 7 else {
    fail("usage: tara-caption-render <text> <size> <r> <g> <b> <output.png> [font.ttf]")
}
let text = args[1]
guard let size = Double(args[2]), size > 0,
      let red = Double(args[3]), let green = Double(args[4]),
      let blue = Double(args[5]) else {
    fail("invalid size or colour")
}
let output = args[6]

var font: CTFont?
if args.count >= 8 {
    let fontURL = URL(fileURLWithPath: args[7]) as CFURL
    CTFontManagerRegisterFontsForURL(fontURL, .process, nil)
    if let descriptors = CTFontManagerCreateFontDescriptorsFromURL(fontURL) as? [CTFontDescriptor],
       let descriptor = descriptors.first {
        font = CTFontCreateWithFontDescriptor(descriptor, CGFloat(size), nil)
    }
}
if font == nil {
    // System Devanagari-capable bold face.
    let descriptor = CTFontDescriptorCreateWithAttributes([
        kCTFontFamilyNameAttribute: "Devanagari Sangam MN",
        kCTFontStyleNameAttribute: "Bold",
    ] as CFDictionary)
    font = CTFontCreateWithFontDescriptor(descriptor, CGFloat(size), nil)
}
guard let ctFont = font else { fail("no caption font") }

let colour = CGColor(red: CGFloat(red) / 255, green: CGFloat(green) / 255,
                     blue: CGFloat(blue) / 255, alpha: 1)
let attributed = NSAttributedString(string: text, attributes: [
    NSAttributedString.Key(kCTFontAttributeName as String): ctFont,
    NSAttributedString.Key(kCTForegroundColorAttributeName as String): colour,
])
let line = CTLineCreateWithAttributedString(attributed)
let bounds = CTLineGetImageBounds(line, nil)
let pad: CGFloat = 6
let width = max(2, Int(ceil(bounds.width + pad * 2)))
let height = max(2, Int(ceil(bounds.height + pad * 2)))
guard let context = CGContext(
    data: nil, width: width, height: height, bitsPerComponent: 8,
    bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else {
    fail("cannot create bitmap context")
}
context.clear(CGRect(x: 0, y: 0, width: width, height: height))
context.textPosition = CGPoint(x: pad - bounds.origin.x,
                               y: pad - bounds.origin.y)
CTLineDraw(line, context)
guard let image = context.makeImage() else { fail("cannot render caption") }
let url = URL(fileURLWithPath: output) as CFURL
guard let destination = CGImageDestinationCreateWithURL(
    url, UTType.png.identifier as CFString, 1, nil) else {
    fail("cannot create PNG destination")
}
CGImageDestinationAddImage(destination, image, nil)
guard CGImageDestinationFinalize(destination) else {
    fail("cannot write PNG")
}
print("\(width)x\(height)")
