import Foundation
import Vision
import ImageIO
import CoreGraphics

guard CommandLine.arguments.count == 3 else { exit(1) }
let sourceURL = URL(fileURLWithPath: CommandLine.arguments[1])
let outputURL = URL(fileURLWithPath: CommandLine.arguments[2])
guard let source = CGImageSourceCreateWithURL(sourceURL as CFURL, nil),
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { exit(1) }
let request = VNDetectFaceRectanglesRequest()
do { try VNImageRequestHandler(cgImage: image).perform([request]) } catch { exit(1) }
guard let face = request.results?.max(by: {
    $0.boundingBox.width * $0.boundingBox.height < $1.boundingBox.width * $1.boundingBox.height
})?.boundingBox else { exit(1) }
// Include the hair and ears, while excluding the body, hands and source pose.
let width = CGFloat(image.width), height = CGFloat(image.height)
let x = max(0, face.minX - face.width * 0.32)
let y = max(0, 1 - face.maxY - face.height * 0.52)
let right = min(1, face.maxX + face.width * 0.32)
let bottom = min(1, 1 - face.minY + face.height * 0.08)
let rect = CGRect(x: x * width, y: y * height, width: (right - x) * width,
                  height: (bottom - y) * height).integral
guard let crop = image.cropping(to: rect),
      let destination = CGImageDestinationCreateWithURL(outputURL as CFURL, "public.png" as CFString, 1, nil)
else { exit(1) }
CGImageDestinationAddImage(destination, crop, nil)
guard CGImageDestinationFinalize(destination) else { exit(1) }
