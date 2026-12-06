import AppKit
import Foundation

guard CommandLine.arguments.count == 3 else {
    fputs("Usage: render_avatar_frames.swift levels.json output-folder\n", stderr)
    exit(2)
}

let levelsURL = URL(fileURLWithPath: CommandLine.arguments[1])
let outputURL = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
let levels = try JSONDecoder().decode([Double].self, from: Data(contentsOf: levelsURL))
let width = 640
let height = 640

func oval(_ rect: NSRect, _ color: NSColor) {
    color.setFill()
    NSBezierPath(ovalIn: rect).fill()
}

for (index, value) in levels.enumerated() {
    guard let bitmap = NSBitmapImageRep(
        bitmapDataPlanes: nil,
        pixelsWide: width,
        pixelsHigh: height,
        bitsPerSample: 8,
        samplesPerPixel: 4,
        hasAlpha: true,
        isPlanar: false,
        colorSpaceName: .deviceRGB,
        bytesPerRow: 0,
        bitsPerPixel: 0
    ), let context = NSGraphicsContext(bitmapImageRep: bitmap) else { continue }

    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = context
    NSColor(calibratedRed: 0.93, green: 0.95, blue: 0.90, alpha: 1).setFill()
    NSBezierPath(rect: NSRect(x: 0, y: 0, width: width, height: height)).fill()
    oval(NSRect(x: 105, y: 80, width: 430, height: 430), NSColor(calibratedRed: 0.78, green: 0.88, blue: 0.80, alpha: 1))

    let shirt = NSBezierPath(roundedRect: NSRect(x: 185, y: 20, width: 270, height: 190), xRadius: 95, yRadius: 95)
    NSColor(calibratedRed: 0.20, green: 0.43, blue: 0.34, alpha: 1).setFill()
    shirt.fill()
    NSBezierPath(rect: NSRect(x: 275, y: 180, width: 90, height: 85)).fill()
    oval(NSRect(x: 205, y: 185, width: 230, height: 315), NSColor(calibratedRed: 0.82, green: 0.62, blue: 0.47, alpha: 1))

    let hair = NSBezierPath()
    hair.move(to: NSPoint(x: 205, y: 408))
    hair.curve(to: NSPoint(x: 430, y: 410), controlPoint1: NSPoint(x: 210, y: 560), controlPoint2: NSPoint(x: 425, y: 560))
    hair.line(to: NSPoint(x: 400, y: 490))
    hair.curve(to: NSPoint(x: 240, y: 482), controlPoint1: NSPoint(x: 360, y: 525), controlPoint2: NSPoint(x: 280, y: 525))
    hair.close()
    NSColor(calibratedRed: 0.15, green: 0.12, blue: 0.11, alpha: 1).setFill()
    hair.fill()

    oval(NSRect(x: 255, y: 360, width: 20, height: 23), .black)
    oval(NSRect(x: 365, y: 360, width: 20, height: 23), .black)
    NSColor(calibratedRed: 0.22, green: 0.08, blue: 0.08, alpha: 1).setFill()
    let mouthHeight = CGFloat(5 + min(1, max(0, value)) * 42)
    NSBezierPath(ovalIn: NSRect(x: 285, y: 278 - mouthHeight / 2, width: 70, height: mouthHeight)).fill()
    if mouthHeight > 17 {
        oval(NSRect(x: 302, y: 275 - mouthHeight / 2, width: 36, height: min(10, mouthHeight / 3)), NSColor(calibratedRed: 0.85, green: 0.28, blue: 0.30, alpha: 1))
    }

    let label = NSString(string: "TARA")
    label.draw(at: NSPoint(x: 275, y: 572), withAttributes: [
        .font: NSFont.systemFont(ofSize: 24, weight: .semibold),
        .foregroundColor: NSColor(calibratedRed: 0.20, green: 0.43, blue: 0.34, alpha: 1)
    ])
    let fileURL = outputURL.appendingPathComponent(String(format: "frame-%06d.png", index))
    if let png = bitmap.representation(using: .png, properties: [:]) {
        try png.write(to: fileURL)
    }
    NSGraphicsContext.restoreGraphicsState()
}
