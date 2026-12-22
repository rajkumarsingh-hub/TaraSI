import Foundation
import Vision
import ImageIO
import CoreGraphics

guard CommandLine.arguments.count == 2 else { exit(1) }
let url = URL(fileURLWithPath: CommandLine.arguments[1])
guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
      let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: 768
      ] as CFDictionary) else { exit(1) }
let request = VNDetectFaceRectanglesRequest()
do { try VNImageRequestHandler(cgImage: image).perform([request]) } catch { exit(1) }
guard let face = request.results?.max(by: { $0.boundingBox.width * $0.boundingBox.height <
                                             $1.boundingBox.width * $1.boundingBox.height })?.boundingBox else { exit(1) }
let width = image.width, height = image.height
var pixels = [UInt8](repeating: 0, count: width * height * 4)
guard let context = CGContext(data: &pixels, width: width, height: height, bitsPerComponent: 8,
    bytesPerRow: width * 4, space: CGColorSpace(name: CGColorSpace.sRGB)!,
    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { exit(1) }
context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
var colors = [(Int, Int, Int)]()
let top = 1 - face.maxY
for (left, right, upper, lower) in [(0.20, 0.38, 0.50, 0.68), (0.62, 0.80, 0.50, 0.68),
                                     (0.38, 0.62, 0.22, 0.34)] {
    let x0 = max(0, Int((face.minX + face.width * left) * Double(width)))
    let x1 = min(width, Int((face.minX + face.width * right) * Double(width)))
    let y0 = max(0, Int((top + face.height * upper) * Double(height)))
    let y1 = min(height, Int((top + face.height * lower) * Double(height)))
    if x0 >= x1 || y0 >= y1 { continue }
    for y in stride(from: y0, to: y1, by: 2) {
        for x in stride(from: x0, to: x1, by: 2) {
            let i = (y * width + x) * 4
            let r = Int(pixels[i]), g = Int(pixels[i+1]), b = Int(pixels[i+2])
            if pixels[i+3] > 220 && r > 45 && r < 250 && r >= g && g > b && r - b > 12 {
                colors.append((r,g,b))
            }
        }
    }
}
guard colors.count >= 30 else { exit(1) }
func median(_ values: [Int]) -> Int { values.sorted()[values.count / 2] }
print(String(format: "#%02X%02X%02X", median(colors.map { $0.0 }),
             median(colors.map { $0.1 }), median(colors.map { $0.2 })))
